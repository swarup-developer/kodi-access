"""Hardened GitHub Releases auto-updater with ETag caching and integrity checks.

Security controls:
- Validates repository slug format (``owner/repo``).
- Enforces HTTPS-only requests to an allowlisted set of GitHub hosts, including
  across HTTP redirects (blocks HTTPS-to-HTTP downgrades and SSRF redirects).
- Caps API JSON size (1 MB), downloaded ZIP size (15 MB), entry count (500),
  single uncompressed file size (5 MB), and total uncompressed size (20 MB).
- Verifies SHA-256 asset digest when provided by GitHub Releases API.
- Uses a fixed local staging filename (never trusts remote ``asset_name``).
- Rejects symlinks, special files, absolute paths, backslash traversal, and
  ``..`` escapes during member-by-member ZIP extraction.
- Rejects XML DTD/ENTITY declarations before parsing ``addon.xml``.
- Prevents downgrade/same-version installs during automatic updates.
- Writes state files atomically with restrictive permissions (``0600``).
"""

from __future__ import annotations

import compileall
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import stat
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from typing import Callable

LOGGER = logging.getLogger("kodi_orca.updater")

DEFAULT_REPO = "swarup-developer/kodi-access"
ADDON_ID = "service.kodi.orca"
ZIP_PREFIX = "kodi-access"

_VER_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA256_RE = re.compile(r"^sha256:([0-9a-fA-F]{64})$")
_UNSAFE_XML_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_NOISE_RE = re.compile(r"[#*_`]+")
_WS_RE = re.compile(r"\s+")


def format_whats_new(notes: str | None, *, max_chars: int = 240) -> str:
    """Convert markdown release notes into a concise spoken 'What's new' summary."""
    if not notes:
        return ""
    lines: list[str] = []
    for raw in notes.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.lower().startswith("what's new") or line.lower().startswith("whats new"):
            continue
        line = line.lstrip("-•* ").strip()
        line = _MD_LINK_RE.sub(r"\1", line)
        line = _MD_NOISE_RE.sub("", line).strip()
        if line:
            lines.append(line.rstrip("."))
    summary = ". ".join(lines)
    summary = _WS_RE.sub(" ", summary).strip()
    if len(summary) <= max_chars:
        return summary
    cut = summary[:max_chars].rsplit(" ", 1)[0].rstrip(".,;:")
    return f"{cut}..."

_ALLOWED_DOWNLOAD_HOSTS = frozenset(
    {
        "github.com",
        "api.github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "codeload.github.com",
    }
)

_MAX_API_BYTES = 1 * 1024 * 1024
_MAX_ZIP_BYTES = 15 * 1024 * 1024
_MAX_FILES = 500
_MAX_SINGLE_FILE_BYTES = 5 * 1024 * 1024
_MAX_TOTAL_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
_MAX_XML_BYTES = 256 * 1024
_COPY_CHUNK = 64 * 1024


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    download_url: str
    asset_name: str
    notes: str = ""
    sha256: str = ""


def _validate_repo(repo: str) -> str:
    if not _REPO_RE.match(repo):
        raise ValueError(f"Invalid repository identifier: {repo!r}")
    return repo


def _validate_github_https_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Refusing non-HTTPS update URL: {url!r}")
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_DOWNLOAD_HOSTS:
        raise ValueError(f"Refusing untrusted update host: {host!r}")
    return url


class _SafeGitHubRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        _validate_github_https_url(resolved)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_SafeGitHubRedirectHandler())


def parse_version(raw: str | None) -> tuple[int, int, int] | None:
    """Parse semantic version strings like 'v1.2.3' or '1.2' into a 3-tuple."""
    if not raw:
        return None
    m = _VER_RE.search(raw.strip().lstrip("vV"))
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))


def is_newer_version(remote: str, local: str) -> bool:
    rv = parse_version(remote)
    lv = parse_version(local)
    if rv is None or lv is None:
        return False
    return rv > lv


def _atomic_write_bytes(path: str, data: bytes, mode: int = 0o600) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", dir=directory)
    try:
        try:
            os.fchmod(fd, mode)
        except Exception:
            pass
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def load_update_state(state_path: str | None) -> dict[str, object]:
    if not state_path or not os.path.isfile(state_path):
        return {}
    try:
        if os.path.getsize(state_path) > _MAX_API_BYTES:
            return {}
        with open(state_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_update_state(state_path: str | None, state: dict[str, object]) -> None:
    if not state_path:
        return
    try:
        payload = json.dumps(state, indent=2).encode("utf-8")
        _atomic_write_bytes(state_path, payload, mode=0o600)
    except Exception as exc:
        LOGGER.debug("Could not persist update state: %s", exc)


def should_check_now(state_path: str | None, interval_hours: int, now: float | None = None) -> bool:
    """Return True if enough time has passed since the last persisted check."""
    state = load_update_state(state_path)
    try:
        last_check = float(state.get("last_check", 0.0) or 0.0)
    except (TypeError, ValueError):
        last_check = 0.0
    current = time.time() if now is None else now
    if last_check <= 0.0 or last_check > current:
        return True
    return (current - last_check) >= max(1, int(interval_hours)) * 3600.0


def _parse_safe_xml(xml_path: str) -> ET.Element:
    size = os.path.getsize(xml_path)
    if size > _MAX_XML_BYTES:
        raise ValueError(f"addon.xml exceeds maximum size ({size} bytes)")
    with open(xml_path, "rb") as fh:
        raw = fh.read(_MAX_XML_BYTES + 1)
    if len(raw) > _MAX_XML_BYTES:
        raise ValueError("addon.xml exceeds maximum size")
    if _UNSAFE_XML_RE.search(raw):
        raise ValueError("Unsafe DTD/ENTITY declaration in addon.xml")
    # DTD/ENTITY rejected and capped at 256 KB above (stdlib-only for Kodi compatibility)
    return ET.fromstring(raw)  # nosec B314


def _safe_extract_zip(zip_path: str, dest_dir: str) -> None:
    dest_real = os.path.realpath(dest_dir)
    total_written = 0
    file_count = 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > _MAX_FILES:
            raise ValueError(f"Archive contains too many entries ({len(infos)})")

        for member in infos:
            raw_name = member.filename.replace("\\", "/")
            if not raw_name or "\x00" in raw_name:
                raise ValueError(f"Unsafe archive path: {member.filename!r}")

            normalized = os.path.normpath(raw_name)
            if os.path.isabs(normalized) or normalized == ".." or normalized.startswith("../"):
                raise ValueError(f"Unsafe archive path: {member.filename!r}")
            if normalized == ".":
                continue

            # Reject symlinks, FIFOs, sockets, and device nodes
            unix_mode = member.external_attr >> 16
            file_type = stat.S_IFMT(unix_mode)
            if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise ValueError(f"Unsafe archive entry type: {member.filename!r}")

            target = os.path.realpath(os.path.join(dest_real, normalized))
            if not (target == dest_real or target.startswith(dest_real + os.sep)):
                raise ValueError(f"Archive path escapes target dir: {member.filename!r}")

            if member.is_dir():
                os.makedirs(target, exist_ok=True)
                continue

            file_count += 1
            if file_count > _MAX_FILES:
                raise ValueError("Archive contains too many files")
            if member.file_size > _MAX_SINGLE_FILE_BYTES:
                raise ValueError(f"Archive entry too large: {member.filename!r}")

            os.makedirs(os.path.dirname(target), exist_ok=True)
            entry_written = 0
            with zf.open(member, "r") as src, open(target, "wb") as dst:
                while True:
                    chunk = src.read(_COPY_CHUNK)
                    if not chunk:
                        break
                    entry_written += len(chunk)
                    total_written += len(chunk)
                    if entry_written > _MAX_SINGLE_FILE_BYTES:
                        raise ValueError(f"Archive entry exceeds size limit: {member.filename!r}")
                    if total_written > _MAX_TOTAL_UNCOMPRESSED_BYTES:
                        raise ValueError("Archive exceeds maximum uncompressed size")
                    dst.write(chunk)


def _find_addon_root(extract_dir: str, expected_id: str = ADDON_ID) -> str:
    candidate = os.path.join(extract_dir, expected_id)
    if os.path.isfile(os.path.join(candidate, "addon.xml")):
        return candidate
    if os.path.isfile(os.path.join(extract_dir, "addon.xml")):
        return extract_dir
    for entry in os.listdir(extract_dir):
        full = os.path.join(extract_dir, entry)
        if os.path.isdir(full) and os.path.isfile(os.path.join(full, "addon.xml")):
            return full
    raise ValueError("addon.xml not found inside update package")


def _verify_addon_xml(addon_root: str, expected_id: str = ADDON_ID) -> str:
    root = _parse_safe_xml(os.path.join(addon_root, "addon.xml"))
    addon_id = root.attrib.get("id", "")
    version = root.attrib.get("version", "")
    if addon_id != expected_id:
        raise ValueError(f"Unexpected add-on ID: {addon_id!r}")
    if not parse_version(version):
        raise ValueError(f"Invalid add-on version in package: {version!r}")
    return version


def _verify_sha256(file_path: str, expected_hex: str) -> None:
    if not expected_hex:
        return
    h = hashlib.sha256()
    with open(file_path, "rb") as fh:
        while True:
            chunk = fh.read(_COPY_CHUNK)
            if not chunk:
                break
            h.update(chunk)
    actual = h.hexdigest().lower()
    if not hmac.compare_digest(actual, expected_hex.lower()):
        raise ValueError("Update archive SHA-256 verification failed")


def _read_limited(resp, max_bytes: int) -> bytes:  # noqa: ANN001
    data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"Response exceeds maximum allowed size ({max_bytes} bytes)")
    return data


def _extract_sha256_digest(asset: dict[str, object]) -> str:
    raw = str(asset.get("digest") or "").strip()
    m = _SHA256_RE.match(raw)
    return m.group(1).lower() if m else ""


def fetch_latest_release(
    current_version: str,
    *,
    repo: str = DEFAULT_REPO,
    timeout: float = 8.0,
    state_path: str | None = None,
) -> UpdateInfo | None:
    """Query GitHub Releases API with ETag caching. Returns ``UpdateInfo`` if newer."""
    repo = _validate_repo(repo)
    state = load_update_state(state_path)
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{ADDON_ID}/{current_version}",
    }
    etag = state.get("etag")
    if isinstance(etag, str) and etag and len(etag) <= 256:
        headers["If-None-Match"] = etag

    url = f"https://api.github.com/repos/{repo}/releases/latest"
    _validate_github_https_url(url)
    req = urllib.request.Request(url, headers=headers)
    opener = _build_opener()
    now_ts = time.time()

    try:
        with opener.open(req, timeout=timeout) as resp:
            new_etag = resp.headers.get("ETag", "")
            body = _read_limited(resp, _MAX_API_BYTES)
            data = json.loads(body.decode("utf-8"))
        if not isinstance(data, dict):
            return None
        state["last_check"] = now_ts
        if new_etag and len(new_etag) <= 256:
            state["etag"] = new_etag
        save_update_state(state_path, state)
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            state["last_check"] = now_ts
            save_update_state(state_path, state)
            LOGGER.debug("Update check 304 Not Modified")
            return None
        if exc.code == 404:
            state["last_check"] = now_ts
            save_update_state(state_path, state)
            LOGGER.debug("No GitHub release published yet for %s", repo)
            return None
        LOGGER.warning("Update check HTTP error %s: %s", exc.code, exc)
        return None
    except Exception as exc:
        LOGGER.debug("Update check failed: %s", exc)
        return None

    if data.get("draft") or data.get("prerelease"):
        return None

    tag = str(data.get("tag_name") or "").strip()
    if not is_newer_version(tag, current_version):
        return None

    assets = data.get("assets") or []
    if not isinstance(assets, list):
        return None

    zip_asset = None
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        if name.endswith(".zip") and (ZIP_PREFIX in name or ADDON_ID in name):
            zip_asset = asset
            break
    if zip_asset is None:
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name") or "")
            if name.endswith(".zip") and not name.startswith("skin."):
                zip_asset = asset
                break
    if zip_asset is None:
        return None

    dl_url = str(zip_asset.get("browser_download_url") or "")
    try:
        _validate_github_https_url(dl_url)
    except ValueError as exc:
        LOGGER.warning("%s", exc)
        return None

    return UpdateInfo(
        version=tag.lstrip("vV"),
        download_url=dl_url,
        asset_name="update.zip",
        notes=str(data.get("body") or "").strip(),
        sha256=_extract_sha256_digest(zip_asset),
    )


def apply_zip_update(
    zip_path: str,
    target_addon_dir: str,
    *,
    expected_id: str = ADDON_ID,
    min_version: str | None = None,
) -> str:
    """Verify and atomically replace ``target_addon_dir`` from ``zip_path``.

    Returns the installed version string from the verified ``addon.xml``.
    """
    if os.path.getsize(zip_path) > _MAX_ZIP_BYTES:
        raise ValueError("Update archive exceeds maximum allowed size")

    parent = os.path.dirname(os.path.abspath(target_addon_dir))
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".kodi_orca_upd_", dir=parent) as tmpdir:
        extract_dir = os.path.join(tmpdir, "extract")
        os.makedirs(extract_dir, exist_ok=True)
        _safe_extract_zip(zip_path, extract_dir)

        new_root = _find_addon_root(extract_dir, expected_id=expected_id)
        new_version = _verify_addon_xml(new_root, expected_id=expected_id)

        if min_version is not None and not is_newer_version(new_version, min_version):
            raise ValueError(
                f"Refusing downgrade or equal version ({new_version} <= {min_version})"
            )

        if not compileall.compile_dir(new_root, quiet=1, force=True):
            raise RuntimeError("Byte-compilation failed for update package")

        backup_dir = os.path.join(tmpdir, "backup")
        staged_dir = os.path.join(tmpdir, "staged")
        shutil.copytree(new_root, staged_dir, symlinks=False)

        had_existing = os.path.lexists(target_addon_dir)
        if had_existing:
            os.replace(target_addon_dir, backup_dir)
        try:
            os.replace(staged_dir, target_addon_dir)
        except Exception:
            if had_existing and os.path.lexists(backup_dir) and not os.path.lexists(target_addon_dir):
                os.replace(backup_dir, target_addon_dir)
            raise

    LOGGER.info("Applied update %s -> %s", new_version, target_addon_dir)
    return new_version


def download_and_install_update(
    info: UpdateInfo,
    target_addon_dir: str,
    *,
    current_version: str,
    timeout: float = 25.0,
    downloader: Callable[[str, str, float], None] | None = None,
) -> str:
    """Download ``info.download_url`` safely and install into ``target_addon_dir``."""
    _validate_github_https_url(info.download_url)
    with tempfile.TemporaryDirectory(prefix="kodi_orca_dl_") as dl_dir:
        # Never trust remote asset_name for filesystem paths
        zip_path = os.path.join(dl_dir, "update.zip")
        if downloader is not None:
            downloader(info.download_url, zip_path, timeout)
            if os.path.getsize(zip_path) > _MAX_ZIP_BYTES:
                raise ValueError("Downloaded update archive exceeds maximum allowed size")
        else:
            req = urllib.request.Request(
                info.download_url,
                headers={"User-Agent": f"{ADDON_ID}/{current_version}"},
            )
            opener = _build_opener()
            written = 0
            with opener.open(req, timeout=timeout) as resp, open(zip_path, "wb") as out:
                while True:
                    chunk = resp.read(_COPY_CHUNK)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > _MAX_ZIP_BYTES:
                        raise ValueError("Downloaded update archive exceeds maximum allowed size")
                    out.write(chunk)

        _verify_sha256(zip_path, info.sha256)
        return apply_zip_update(
            zip_path,
            target_addon_dir,
            min_version=current_version,
        )
