"""Typed settings wrapper for Kodi Orca Screen Reader."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class ReaderSettings:
    enabled: bool = True
    backend: str = "auto"
    speech_rate: int = 0
    punctuation: str = "some"
    interrupt_on_focus: bool = True
    announce_startup: bool = True
    play_sounds: bool = True
    auto_install_keymap: bool = True
    speak_list_count: bool = True
    speak_label2: bool = True
    speak_item_state: bool = True
    speak_folder_type: bool = True
    speak_pvr_details: bool = True
    speak_setting_help: bool = False
    speak_dialog_body: bool = True
    speak_notifications: bool = True
    speak_progress: bool = True
    speak_playback: bool = True
    speak_seek_status: bool = True
    speak_volume: bool = True
    speak_keyboard_text: bool = True
    speak_keyboard_keys: bool = True
    hide_dead_channels: bool = False
    subtitle_reader: bool = False
    subtitle_duck_volume: bool = True
    audio_ducking_preset: str = "balanced"
    auto_audio_description: bool = True
    pause_when_unfocused: bool = True
    brief_mode: bool = False
    first_run_completed: bool = False
    auto_update: bool = True
    update_interval_hours: int = 6
    poll_interval_ms: int = 25
    progress_interval_sec: int = 4
    debug_logging: bool = False


def _get_bool(addon: Any, setting_id: str, default: bool) -> bool:
    try:
        raw = addon.getSetting(setting_id)
        if raw == "":
            return default
        return raw.strip().lower() in {"true", "1", "yes"}
    except Exception:
        return default


def _get_int(addon: Any, setting_id: str, default: int, lo: int, hi: int) -> int:
    try:
        raw = addon.getSetting(setting_id)
        if raw == "":
            return default
        return max(lo, min(hi, int(float(raw))))
    except Exception:
        return default


def _get_str(addon: Any, setting_id: str, default: str) -> str:
    try:
        raw = addon.getSetting(setting_id)
        return raw.strip() if raw else default
    except Exception:
        return default


def load_settings(addon: Any) -> ReaderSettings:
    """Load settings safely from an ``xbmcaddon.Addon`` instance."""
    return ReaderSettings(
        enabled=_get_bool(addon, "enabled", True),
        backend=_get_str(addon, "backend", "auto"),
        speech_rate=_get_int(addon, "speech_rate", 0, -100, 100),
        punctuation=_get_str(addon, "punctuation", "some"),
        interrupt_on_focus=_get_bool(addon, "interrupt_on_focus", True),
        announce_startup=_get_bool(addon, "announce_startup", True),
        play_sounds=_get_bool(addon, "play_sounds", True),
        auto_install_keymap=_get_bool(addon, "auto_install_keymap", True),
        speak_list_count=_get_bool(addon, "speak_list_count", True),
        speak_label2=_get_bool(addon, "speak_label2", True),
        speak_item_state=_get_bool(addon, "speak_item_state", True),
        speak_folder_type=_get_bool(addon, "speak_folder_type", True),
        speak_pvr_details=_get_bool(addon, "speak_pvr_details", True),
        speak_setting_help=_get_bool(addon, "speak_setting_help", False),
        speak_dialog_body=_get_bool(addon, "speak_dialog_body", True),
        speak_notifications=_get_bool(addon, "speak_notifications", True),
        speak_progress=_get_bool(addon, "speak_progress", True),
        speak_playback=_get_bool(addon, "speak_playback", True),
        speak_seek_status=_get_bool(addon, "speak_seek_status", True),
        speak_volume=_get_bool(addon, "speak_volume", True),
        speak_keyboard_text=_get_bool(addon, "speak_keyboard_text", True),
        speak_keyboard_keys=_get_bool(addon, "speak_keyboard_keys", True),
        hide_dead_channels=_get_bool(addon, "hide_dead_channels", False),
        subtitle_reader=_get_bool(addon, "subtitle_reader", False),
        subtitle_duck_volume=_get_bool(addon, "subtitle_duck_volume", True),
        audio_ducking_preset=_get_str(addon, "audio_ducking_preset", "balanced"),
        auto_audio_description=_get_bool(addon, "auto_audio_description", True),
        pause_when_unfocused=_get_bool(addon, "pause_when_unfocused", True),
        brief_mode=_get_bool(addon, "brief_mode", False),
        first_run_completed=_get_bool(addon, "first_run_completed", False),
        auto_update=_get_bool(addon, "auto_update", True),
        update_interval_hours=_get_int(addon, "update_interval_hours", 6, 1, 72),
        poll_interval_ms=_get_int(addon, "poll_interval_ms", 25, 15, 200),
        progress_interval_sec=_get_int(addon, "progress_interval_sec", 4, 2, 15),
        debug_logging=_get_bool(addon, "debug_logging", False),
    )
