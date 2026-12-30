"""Kodi UI state observer and announcement builder.

All Kodi API access is injected through a tiny ``KodiStateProvider`` protocol
so the full reader logic can be unit-tested cleanly without Kodi running.
"""

from __future__ import annotations

import time
from typing import Callable, Protocol

from settings import ReaderSettings
from text_utils import (
    clean_kodi_text,
    describe_keyboard_edit,
    format_friendly_label,
    format_list_position,
    format_progress,
    join_parts,
    looks_masked,
)

# Kodi dialog checks mapped to readable names and label control IDs
_TEXT_DIALOGS: tuple[tuple[str, tuple[int, ...], tuple[int, ...]], ...] = (
    ("yesnodialog", (1,), (9, 401, 402)),
    ("okdialog", (1,), (9, 401, 402)),
    ("textviewer", (1,), (5, 11)),
)

_SIMPLE_DIALOGS: tuple[tuple[str, tuple[int, ...]], ...] = (
    ("contextmenu", (1,)),
    ("selectdialog", (1,)),
    ("shutdownmenu", (1,)),
    ("addonsettings", (20, 2, 1)),
    ("dialogsettings", (2, 1)),
    ("sliderdialog", (10, 1)),
    ("numericinput", (1,)),
)


class KodiStateProvider(Protocol):
    def get_info_label(self, label: str) -> str: ...
    def get_cond_visibility(self, cond: str) -> bool: ...


class KodiReader:
    """Polls Kodi infolabels and emits concise, natural screen reader announcements."""

    def __init__(
        self,
        provider: KodiStateProvider,
        speak: Callable[..., None],
        settings: ReaderSettings,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._provider = provider
        self._speak = speak
        self._settings = settings
        self._clock = clock

        self._last_window = ""
        self._last_focus_key: tuple[str, ...] = ()
        self._last_dialog_sig = ""
        self._last_notification_sig = ""
        self._last_progress_value: int | None = None
        self._last_progress_time = 0.0
        self._last_keyboard_text = ""
        self._last_numeric_text = ""
        self._last_playback_state = ""
        self._last_volume_sig = ""
        self._last_slider_text = ""

    def update_settings(self, settings: ReaderSettings) -> None:
        self._settings = settings

    def reset(self) -> None:
        self._last_window = ""
        self._last_focus_key = ()
        self._last_dialog_sig = ""
        self._last_notification_sig = ""
        self._last_progress_value = None
        self._last_progress_time = 0.0
        self._last_keyboard_text = ""
        self._last_numeric_text = ""
        self._last_playback_state = ""
        self._last_volume_sig = ""
        self._last_slider_text = ""

    def _info(self, expr: str) -> str:
        return clean_kodi_text(self._provider.get_info_label(expr))

    def _vis(self, cond: str) -> bool:
        try:
            return bool(self._provider.get_cond_visibility(cond))
        except Exception:
            return False

    def _first_non_empty(self, control_ids: tuple[int, ...]) -> str:
        for cid in control_ids:
            text = self._info(f"Control.GetLabel({cid})")
            if text:
                return text
        return ""

    def _read_dialog_announcement(self) -> tuple[str, str]:
        """Return (signature, announcement) for an active special dialog."""
        if not self._settings.speak_dialog_body:
            return "", ""

        for win_name, heading_ids, body_ids in _TEXT_DIALOGS:
            if self._vis(f"Window.IsActive({win_name})"):
                heading = self._first_non_empty(heading_ids)
                body = self._first_non_empty(body_ids)
                sig = f"{win_name}:{heading}:{body}"
                return sig, join_parts(heading, body)

        if self._vis("Window.IsActive(virtualkeyboard)"):
            heading = self._info("Control.GetLabel(311)") or "Keyboard"
            text = self._info("Control.GetLabel(312)")
            sig = f"virtualkeyboard:{heading}"
            if text and not looks_masked(text):
                return sig, join_parts(heading, text)
            return sig, heading

        if self._vis("Window.IsActive(numericinput)"):
            heading = self._info("Control.GetLabel(1)") or "Number input"
            value = self._info("Control.GetLabel(4)")
            sig = f"numericinput:{heading}"
            return sig, join_parts(heading, value)

        for win_name, heading_ids in _SIMPLE_DIALOGS:
            if self._vis(f"Window.IsActive({win_name})"):
                heading = self._first_non_empty(heading_ids)
                sig = f"{win_name}:{heading}"
                return sig, heading

        return "", ""

    def _check_notification(self) -> None:
        if not self._settings.speak_notifications:
            return
        if not self._vis("Window.IsActive(notification)"):
            self._last_notification_sig = ""
            return
        title = self._info("Control.GetLabel(401)")
        body = self._info("Control.GetLabel(402)")
        msg = join_parts(title, body)
        if not msg:
            return
        sig = msg.lower()
        if sig != self._last_notification_sig:
            self._last_notification_sig = sig
            self._speak(f"Notification, {msg}", interrupt=False)

    def _check_progress(self, now: float) -> None:
        if not self._settings.speak_progress:
            return
        active = self._vis("Window.IsActive(progressdialog)")
        if not active:
            self._last_progress_value = None
            self._last_progress_time = 0.0
            return
        percent = format_progress(self._info("System.Progressbar"))
        if percent is None:
            return
        interval = max(1.0, float(self._settings.progress_interval_sec))
        changed = self._last_progress_value != percent
        due = (now - self._last_progress_time) >= interval or percent in (0, 100)
        if changed and due:
            self._last_progress_value = percent
            self._last_progress_time = now
            heading = self._info("Control.GetLabel(1)")
            line = self._info("Control.GetLabel(2)") or self._info("Control.GetLabel(9)")
            self._speak(join_parts(heading, line, f"{percent} percent"), interrupt=False)

    def _check_keyboard_and_numeric(self) -> None:
        if not self._settings.speak_keyboard_text:
            return
        if self._vis("Window.IsActive(virtualkeyboard)"):
            raw = self._provider.get_info_label("Control.GetLabel(312)") or ""
            current = clean_kodi_text(raw)
            if current != self._last_keyboard_text:
                if looks_masked(current):
                    if len(current) > len(self._last_keyboard_text):
                        self._speak("star", interrupt=True)
                    elif len(current) < len(self._last_keyboard_text):
                        self._speak("deleted", interrupt=True)
                else:
                    diff = describe_keyboard_edit(self._last_keyboard_text, current)
                    if diff:
                        self._speak(diff, interrupt=True)
                self._last_keyboard_text = current
        else:
            self._last_keyboard_text = ""

        if self._vis("Window.IsActive(numericinput)"):
            value = self._info("Control.GetLabel(4)")
            if value != self._last_numeric_text:
                self._last_numeric_text = value
                if value:
                    self._speak(value, interrupt=True)
        else:
            self._last_numeric_text = ""

    def _check_playback_and_volume(self) -> str:
        """Announce playback/volume changes. Returns the announced playback title, if any."""
        announced_title = ""
        if self._settings.speak_playback:
            if self._vis("Player.HasMedia"):
                if self._vis("Player.Paused"):
                    state = "paused"
                elif self._vis("Player.Playing"):
                    state = "playing"
                else:
                    state = "loading"
                title = self._info("Player.Title")
                sig = f"{state}:{title}"
                if sig != self._last_playback_state:
                    prev = self._last_playback_state
                    self._last_playback_state = sig
                    if prev or state in ("paused", "playing"):
                        if state == "paused":
                            self._speak(join_parts("Paused", title), interrupt=False)
                            announced_title = title
                        elif state == "playing":
                            self._speak(join_parts("Playing", title), interrupt=False)
                            announced_title = title
            elif self._last_playback_state:
                self._last_playback_state = ""
                self._speak("Stopped", interrupt=False)

        if self._settings.speak_volume:
            muted = self._vis("Player.Muted")
            volume = self._info("Player.Volume")
            sig = f"{muted}:{volume}"
            if self._last_volume_sig and sig != self._last_volume_sig:
                if self._vis("Window.IsActive(volumebar)") or muted:
                    msg = "Muted" if muted else join_parts("Volume", volume)
                    self._speak(msg, interrupt=True)
            self._last_volume_sig = sig
        return announced_title

    def _build_focus_text(self) -> tuple[tuple[str, ...], str]:
        ctrl_id = self._info("System.CurrentControlID")
        ctrl_label = format_friendly_label(self._info("System.CurrentControl"))
        item_label = format_friendly_label(self._info("ListItem.Label"))
        item_label2 = self._info("ListItem.Label2") if self._settings.speak_label2 else ""
        addon_status = self._info("ListItem.Property(Addon.Status)")
        cur_item = self._info("Container.CurrentItem")
        num_items = self._info("Container.NumItems")
        folder = self._info("Container.FolderName")

        # Prefer ListItem.Label when navigating a list container
        primary = item_label or ctrl_label
        secondary = ""
        if item_label and ctrl_label and ctrl_label.lower() != item_label.lower():
            # In settings/menus ctrl_label sometimes carries the toggle value
            if len(ctrl_label) <= 40 and item_label.lower() not in ctrl_label.lower():
                secondary = item_label2 or ctrl_label
            else:
                secondary = item_label2
        else:
            secondary = item_label2

        pos = ""
        if self._settings.speak_list_count and item_label:
            pos = format_list_position(cur_item, num_items)

        text = join_parts(primary, secondary, addon_status, pos)
        key = (ctrl_id, primary, secondary, addon_status, cur_item, num_items, folder)
        return key, text

    def poll(self) -> None:
        """Perform a single UI state poll tick."""
        if not self._settings.enabled:
            return

        now = self._clock()
        self._check_notification()
        self._check_progress(now)
        self._check_keyboard_and_numeric()
        announced_title = self._check_playback_and_volume()

        window_name = self._info("System.CurrentWindow")
        folder_name = self._info("Container.FolderName")
        window_announcement = ""

        if window_name and window_name != self._last_window:
            self._last_window = window_name
            self._last_focus_key = ()
            window_announcement = join_parts(window_name, folder_name)

        dialog_sig, dialog_text = self._read_dialog_announcement()
        if dialog_sig != self._last_dialog_sig:
            self._last_dialog_sig = dialog_sig
            if dialog_text:
                window_announcement = join_parts(dialog_text, window_announcement)
                self._last_focus_key = ()

        if self._vis("Window.IsActive(sliderdialog)"):
            slider_val = self._info("Control.GetLabel(11)") or self._info("Control.GetLabel(12)")
            if slider_val and slider_val != self._last_slider_text and not window_announcement:
                self._last_slider_text = slider_val
                self._speak(slider_val, interrupt=True)
                return
            self._last_slider_text = slider_val
        else:
            self._last_slider_text = ""

        focus_key, focus_text = self._build_focus_text()
        focus_changed = focus_key != self._last_focus_key
        if focus_changed:
            self._last_focus_key = focus_key

        if window_announcement and focus_text:
            self._speak(
                join_parts(window_announcement, focus_text),
                interrupt=self._settings.interrupt_on_focus,
            )
        elif window_announcement:
            self._speak(window_announcement, interrupt=self._settings.interrupt_on_focus)
        elif focus_changed and focus_text:
            if (
                announced_title
                and not window_announcement
                and focus_text.lower() == announced_title.lower()
            ):
                return
            self._speak(focus_text, interrupt=self._settings.interrupt_on_focus)

    def announce_current_window(self) -> None:
        window_name = self._info("System.CurrentWindow")
        folder = self._info("Container.FolderName")
        pos = format_list_position(
            self._info("Container.CurrentItem"),
            self._info("Container.NumItems"),
        )
        focus_key, focus_text = self._build_focus_text()
        self._last_focus_key = focus_key
        msg = join_parts(window_name, folder, focus_text, pos) or "Unknown window"
        self._speak(msg, interrupt=True)

    def announce_extra_info(self) -> None:
        parts = [
            self._info("ListItem.Label"),
            self._info("ListItem.Year"),
            self._info("ListItem.Duration"),
            self._info("ListItem.Genre"),
            self._info("ListItem.Rating"),
            self._info("ListItem.Artist"),
            self._info("ListItem.Album"),
            self._info("ListItem.Property(Addon.Version)"),
            self._info("ListItem.Property(Addon.Summary)"),
            self._info("ListItem.Property(Addon.Description)"),
            self._info("ListItem.Plot"),
            self._info("ListItem.Comment"),
        ]
        msg = join_parts(*parts) or "No additional details"
        self._speak(msg, interrupt=True)

    def announce_playback_status(self) -> None:
        if not self._vis("Player.HasMedia"):
            self._speak("Nothing playing", interrupt=True)
            return
        state = "Paused" if self._vis("Player.Paused") else "Playing"
        title = self._info("Player.Title")
        cur_time = self._info("Player.Time")
        duration = self._info("Player.Duration")
        time_part = f"{cur_time} of {duration}" if cur_time and duration else cur_time
        msg = join_parts(state, title, time_part)
        self._speak(msg, interrupt=True)
