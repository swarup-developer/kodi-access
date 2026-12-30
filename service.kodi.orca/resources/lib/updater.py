"""Safe GitHub Releases auto-updater with ETag caching and persistent state.

Checks the latest GitHub release for ``swarup-developer/kodi-orca-reader``,
caches ``ETag`` and ``last_check`` timestamps so Kodi restarts never exhaust
GitHub API rate limits, verifies downloaded ZIP archives (path safety, matching
add-on ID, Python byte-compilation), and swaps the add-on folder atomically
while leaving ``userdata/addon_data`` untouched.
"""

from __future__ import annotations

import compileall
import json
import logging
import os
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from typing import Callable

LOGGER = logging.getLogger("kodi_orca.updater")

DEFAULT_REPO = "swarup-developer/kodi-orca-reader"
ADDON_ID = "service.kodi.orca"
_VER_RE = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?")


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    download_url: str
    asset_name: str
    notes: str = ""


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


def load_update_state(state_path: str | None) -> dict[str, object]:
    if not state_path or not os.path.isfile(state_path):
        return {}
    try:
        with open(state_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_update_state(state_path: str | None, state: dict[str, object]) -> None:
    if not state_path:
        return
    try:
        os.makedirs(os.path.dirname(state_path), exist_ok=True)
        tmp = f"{state_path}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)
        os.replace(tmp, state_path)
    except Exception as exc:
        LOGGER.debug("Could not persist update state: %s", exc)


def should_check_now(state_path: str | None, interval_hours: int, now: float | None = None) -> bool:
    """Return True if enough time has passed since the last persisted check."""
    state = load_update_state(state_path)
    last_check = float(state.get("last_check", 0.0) or 0.0)
    current = time.time() if now is None else now
    if last_check <= 0.0:
        return True
    return (current - last_check) >= max(1, int(interval_hours)) * 3600.0


def _safe_extract_zip(zip_path: str, dest_dir: str) -> None:
    dest_real = os.path.realpath(dest_dir)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_path = os.path.normpath(member.filename)
            if os.path.isabs(member_path) or member_path.startswith(".."):
                raise ValueError(f"Unsafe archive path: {member.filename}")
            target = os.path.realpath(os.path.join(dest_real, member_path))
            if not (target == dest_real or target.startswith(dest_real + os.sep)):
                raise ValueError(f"Archive path escapes target dir: {member.filename}")
        zf.extractall(dest_real)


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
    tree = ET.parse(os.path.join(addon_root, "addon.xml"))
    root = tree.getroot()
    addon_id = root.attrib.get("id", "")
    version = root.attrib.get("version", "")
    if addon_id != expected_id:
        raise ValueError(f"Unexpected add-on ID: {addon_id!r}")
    if not parse_version(version):
        raise ValueError(f"Invalid add-on version in package: {version!r}")
    return version


def fetch_latest_release(
    current_version: str,
    *,
    repo: str = DEFAULT_REPO,
    timeout: float = 8.0,
    state_path: str | None = None,
) -> UpdateInfo | None:
    """Query GitHub Releases API with ETag caching. Returns ``UpdateInfo`` if newer."""
    state = load_update_state(state_path)
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{ADDON_ID}/{current_version}",
    }
    etag = state.get("etag")
    if isinstance(etag, str) and etag:
        headers["If-None-Match"] = etag

    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(url, headers=headers)
    now_ts = time.time()

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            new_etag = resp.headers.get("ETag", "")
            data = json.loads(resp.read().decode("utf-8"))
        state["last_check"] = now_ts
        if new_etag:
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
    zip_asset = None
    for asset in assets:
        name = str(asset.get("name") or "")
        if name.endswith(".zip") and ADDON_ID in name:
            zip_asset = asset
            break
    if zip_asset is None:
        for asset in assets:
            if str(asset.get("name") or "").endswith(".zip"):
                zip_asset = asset
                break
    if zip_asset is None:
        return None

    dl_url = str(zip_asset.get("browser_download_url") or "")
    if not dl_url.startswith("https://"):
        return None

    return UpdateInfo(
        version=tag.lstrip("vV"),
        download_url=dl_url,
        asset_name=str(zip_asset.get("name") or "update.zip"),
        notes=str(data.get("body") or "").strip(),
    )


def apply_zip_update(
    zip_path: str,
    target_addon_dir: str,
    *,
    expected_id: str = ADDON_ID,
) -> str:
    """Verify and atomically replace ``target_addon_dir`` from ``zip_path``.

    Returns the installed version string from the verified ``addon.xml``.
    """
    parent = os.path.dirname(os.path.abspath(target_addon_dir))
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".kodi_orca_upd_", dir=parent) as tmpdir:
        extract_dir = os.path.join(tmpdir, "extract")
        os.makedirs(extract_dir, exist_ok=True)
        _safe_extract_zip(zip_path, extract_dir)

        new_root = _find_addon_root(extract_dir, expected_id=expected_id)
        new_version = _verify_addon_xml(new_root, expected_id=expected_id)

        if not compileall.compile_dir(new_root, quiet=1, force=True):
            raise RuntimeError("Byte-compilation failed for update package")

        backup_dir = os.path.join(tmpdir, "backup")
        staged_dir = os.path.join(tmpdir, "staged")
        shutil.copytree(new_root, staged_dir)

        had_existing = os.path.exists(target_addon_dir)
        if had_existing:
            os.replace(target_addon_dir, backup_dir)
        try:
            os.replace(staged_dir, target_addon_dir)
        except Exception:
            if had_existing and os.path.exists(backup_dir) and not os.path.exists(target_addon_dir):
                os.replace(backup_dir, target_addon_dir)
            raise

    LOGGER.info("Applied update %s -> %s", new_version, target_addon_dir)
    return new_version


def download_and_install_update(
    info: UpdateInfo,
    target_addon_dir: str,
    *,
    current_version: str = "0.0.0",
    timeout: float = 25.0,
    downloader: Callable[[str, str, float], None] | None = None,
) -> str:
    """Download ``info.download_url`` and install it into ``target_addon_dir``."""
    with tempfile.TemporaryDirectory(prefix="kodi_orca_dl_") as dl_dir:
        zip_path = os.path.join(dl_dir, info.asset_name or "update.zip")
        if downloader is not None:
            downloader(info.download_url, zip_path, timeout)
        else:
            req = urllib.request.Request(
                info.download_url,
                headers={"User-Agent": f"{ADDON_ID}/{current_version}"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp, open(zip_path, "wb") as out:
                shutil.copyfileobj(resp, out)
        return apply_zip_update(zip_path, target_addon_dir)
