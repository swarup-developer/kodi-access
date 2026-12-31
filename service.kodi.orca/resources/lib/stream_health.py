"""Dead-stream health checker for user-configured IPTV/M3U playlists.

Quietly probes HTTP/HTTPS stream URLs with bounded concurrency and short
timeouts (HEAD with tiny Range GET fallback), caches alive/offline results
atomically in ``stream_health.json``, and lets Channel Finder hide broken
streams so users don't waste time clicking dead links.
"""

from __future__ import annotations

import concurrent.futures
import ipaddress
import json
import logging
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable

LOGGER = logging.getLogger("kodi_orca.health")

_MAX_CACHE_BYTES = 2 * 1024 * 1024
_DEFAULT_TTL_SEC = 24 * 3600.0
_MAX_WORKERS = 6
_PROBE_TIMEOUT_SEC = 4.0


def is_safe_stream_url(url: str) -> bool:
    """Allow only http/https URLs and block loopback/link-local metadata targets."""
    if not url:
        return False
    try:
        parsed = urllib.parse.urlparse(url.strip())
    except Exception:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "ip6-localhost"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            return False
    except ValueError:
        # Hostname, not literal IP
        pass
    return True


def _atomic_write_json(path: str, payload: object) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".hlth_", dir=directory)
    try:
        try:
            os.fchmod(fd, 0o600)
        except Exception:
            pass
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def load_health_cache(path: str | None) -> dict[str, dict[str, Any]]:
    if not path or not os.path.isfile(path):
        return {}
    try:
        if os.path.getsize(path) > _MAX_CACHE_BYTES:
            return {}
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_health_cache(path: str | None, cache: dict[str, dict[str, Any]]) -> None:
    if not path:
        return
    try:
        _atomic_write_json(path, cache)
    except Exception as exc:
        LOGGER.debug("Could not save health cache: %s", exc)


def clear_health_cache(path: str | None) -> None:
    if not path or not os.path.isfile(path):
        return
    try:
        os.remove(path)
    except OSError:
        pass


def is_known_dead(
    cache: dict[str, dict[str, Any]],
    key: str,
    *,
    ttl_sec: float = _DEFAULT_TTL_SEC,
    now: float | None = None,
) -> bool:
    entry = cache.get(key)
    if not isinstance(entry, dict):
        return False
    if entry.get("ok", True):
        return False
    checked_at = float(entry.get("checked_at", 0.0) or 0.0)
    current = time.time() if now is None else now
    return (current - checked_at) < ttl_sec


class _SafeStreamRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block redirects to loopback, link-local, unspecified, or non-HTTP(S) URLs."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        if not is_safe_stream_url(resolved):
            raise urllib.error.URLError(f"Refusing unsafe redirect target: {resolved!r}")
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _build_safe_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_SafeStreamRedirectHandler())


def probe_stream_url(url: str, *, timeout: float = _PROBE_TIMEOUT_SEC) -> tuple[bool, int]:
    """Return ``(is_alive, http_status)`` without downloading the stream."""
    if not is_safe_stream_url(url):
        return False, 0

    headers = {"User-Agent": "kodi-access/3.0"}
    opener = _build_safe_opener()
    # Try HEAD first
    try:
        req = urllib.request.Request(url, method="HEAD", headers=headers)
        with opener.open(req, timeout=timeout) as resp:
            code = int(getattr(resp, "status", 200))
            return 200 <= code < 400, code
    except urllib.error.HTTPError as exc:
        # Many HLS servers reject HEAD with 403/405; fall through to tiny Range GET
        if exc.code not in (400, 403, 405, 501):
            return False, int(exc.code)
    except Exception:
        pass

    # Fallback: tiny Range GET reading at most 1 KB
    try:
        get_headers = dict(headers)
        get_headers["Range"] = "bytes=0-1023"
        req = urllib.request.Request(url, method="GET", headers=get_headers)
        with opener.open(req, timeout=timeout) as resp:
            resp.read(1024)
            code = int(getattr(resp, "status", 200))
            return 200 <= code < 400, code
    except urllib.error.HTTPError as exc:
        return False, int(exc.code)
    except Exception:
        return False, 0


def check_streams(
    items: list[tuple[str, str]],
    *,
    cache_path: str | None = None,
    max_workers: int = _MAX_WORKERS,
    timeout: float = _PROBE_TIMEOUT_SEC,
    prober: Callable[[str], tuple[bool, int]] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> tuple[int, int]:
    """Check ``[(key, stream_url), ...]`` concurrently and update the cache.

    Returns ``(alive_count, dead_count)``.
    """
    cache = load_health_cache(cache_path)
    total = len(items)
    if total == 0:
        return 0, 0

    probe_fn = prober if prober is not None else (lambda u: probe_stream_url(u, timeout=timeout))
    alive = 0
    dead = 0
    done = 0
    now_ts = time.time()

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(max_workers, 8))) as pool:
        future_map = {pool.submit(probe_fn, url): key for key, url in items if url}
        for fut in concurrent.futures.as_completed(future_map):
            key = future_map[fut]
            try:
                ok, status = fut.result()
            except Exception:
                ok, status = False, 0
            cache[key] = {"ok": bool(ok), "status": int(status), "checked_at": now_ts}
            if ok:
                alive += 1
            else:
                dead += 1
            done += 1
            if on_progress is not None:
                on_progress(done, total)

    save_health_cache(cache_path, cache)
    return alive, dead
