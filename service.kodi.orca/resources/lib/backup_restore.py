"""Safe Backup & Restore for Kodi Access favorites, profiles, reminders, and settings."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from typing import Any

LOGGER = logging.getLogger("kodi_orca.backup")

BACKUP_SCHEMA_VERSION = 1
_MAX_BACKUP_BYTES = 5 * 1024 * 1024

_MANAGED_FILES = (
    "channels.json",
    "reminders.json",
    "stream_health.json",
)

SETTING_KEYS = (
    "enabled",
    "backend",
    "speech_rate",
    "punctuation",
    "interrupt_on_focus",
    "announce_startup",
    "play_sounds",
    "auto_install_keymap",
    "speak_list_count",
    "speak_label2",
    "speak_item_state",
    "speak_folder_type",
    "speak_pvr_details",
    "speak_setting_help",
    "speak_dialog_body",
    "speak_notifications",
    "speak_progress",
    "speak_playback",
    "speak_seek_status",
    "speak_volume",
    "speak_keyboard_text",
    "speak_keyboard_keys",
    "hide_dead_channels",
    "subtitle_reader",
    "subtitle_duck_volume",
    "audio_ducking_preset",
    "auto_audio_description",
    "pause_when_unfocused",
    "brief_mode",
    "auto_update",
    "update_interval_hours",
    "poll_interval_ms",
    "progress_interval_sec",
    "debug_logging",
)


def _atomic_write_json(path: str, payload: object) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".bak_", dir=directory)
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


def export_backup(
    profile_dir: str,
    dest_path: str,
    *,
    addon: Any = None,
    version: str = "",
) -> str:
    """Export all Kodi Access user data and settings to a single JSON file."""
    if os.path.islink(dest_path):
        raise ValueError(f"Refusing to write backup to symlink: {dest_path!r}")
    files_data: dict[str, Any] = {}
    for fname in _MANAGED_FILES:
        fpath = os.path.join(profile_dir, fname)
        if os.path.islink(fpath):
            continue
        if os.path.isfile(fpath) and os.path.getsize(fpath) <= _MAX_BACKUP_BYTES:
            try:
                with open(fpath, "r", encoding="utf-8") as fh:
                    files_data[fname] = json.load(fh)
            except Exception as exc:
                LOGGER.debug("Skipping %s in backup: %s", fname, exc)

    settings_data: dict[str, str] = {}
    if addon is not None:
        for key in SETTING_KEYS:
            try:
                val = addon.getSetting(key)
                if val != "":
                    settings_data[key] = str(val)
            except Exception:
                pass

    bundle = {
        "schema_version": BACKUP_SCHEMA_VERSION,
        "addon_id": "service.kodi.orca",
        "version": version,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "files": files_data,
        "settings": settings_data,
    }
    _atomic_write_json(dest_path, bundle)
    return dest_path


def import_backup(
    backup_path: str,
    profile_dir: str,
    *,
    addon: Any = None,
) -> tuple[int, int]:
    """Validate and restore a Kodi Access backup JSON.

    Returns ``(restored_files_count, restored_settings_count)``.
    """
    if not backup_path or os.path.islink(backup_path) or not os.path.isfile(backup_path):
        raise ValueError("Backup file not found")
    if os.path.getsize(backup_path) > _MAX_BACKUP_BYTES:
        raise ValueError("Backup file exceeds maximum allowed size")

    with open(backup_path, "r", encoding="utf-8") as fh:
        bundle = json.load(fh)

    if not isinstance(bundle, dict):
        raise ValueError("Invalid backup format")
    if bundle.get("addon_id") != "service.kodi.orca":
        raise ValueError("Backup does not belong to Kodi Access")
    schema = bundle.get("schema_version")
    if type(schema) is not int or not (1 <= schema <= BACKUP_SCHEMA_VERSION):
        raise ValueError(f"Unsupported backup schema version: {schema!r}")

    os.makedirs(profile_dir, exist_ok=True)
    restored_files = 0
    raw_files = bundle.get("files")
    if isinstance(raw_files, dict):
        for fname in _MANAGED_FILES:
            if fname in raw_files and isinstance(raw_files[fname], (dict, list)):
                target = os.path.join(profile_dir, fname)
                if os.path.islink(target):
                    raise ValueError(f"Refusing to overwrite symlink: {fname!r}")
                _atomic_write_json(target, raw_files[fname])
                restored_files += 1

    restored_settings = 0
    raw_settings = bundle.get("settings")
    if addon is not None and isinstance(raw_settings, dict):
        allowed = set(SETTING_KEYS)
        for key, val in raw_settings.items():
            if key in allowed and isinstance(val, (str, int, float, bool)):
                try:
                    addon.setSetting(key, str(val).lower() if isinstance(val, bool) else str(val))
                    restored_settings += 1
                except Exception:
                    pass

    return restored_files, restored_settings
