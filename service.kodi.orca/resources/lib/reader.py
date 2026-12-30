"""Ultra-fast Kodi UI state observer and announcement builder.

Supports all standard Kodi 21 Estuary windows including Add-on Browser,
Add-on Information (Install/Update/Configure/Disable/Uninstall buttons),
File Browser (Install from ZIP), parent folder entries, Media Info dialogs,
Settings categories, Sliders, Virtual Keyboard, Numeric Input, Progress,
Notifications, Playback, Seeking, Volume, and Empty lists.
"""

from __future__ import annotations

import time
from typing import Callable, Protocol

from settings import ReaderSettings
from text_utils import (
    clean_kodi_text,
    describe_keyboard_edit,
    format_episode_tag,
    format_friendly_label,
    format_list_position,
    format_progress,
    join_parts,
    looks_masked,
)

# Kodi 21 valid window definitions: (window_name, fallback_title, heading_ids, body_ids)
_TEXT_DIALOGS: tuple[tuple[str, str, tuple[int, ...], tuple[int, ...]], ...] = (
    ("yesnodialog", "Yes or no", (1,), (9, 401, 402)),
    ("okdialog", "Dialog", (1,), (9, 401, 402)),
    ("textviewer", "Text viewer", (1,), (5, 11)),
)

_SIMPLE_DIALOGS: tuple[tuple[str, str, tuple[int, ...]], ...] = (
    ("contextmenu", "Context menu", (1,)),
    ("selectdialog", "Select", (1,)),
    ("shutdownmenu", "Power menu", (1,)),
    ("filebrowser", "File browser", (412, 1)),
    ("addonsettings", "Add-on settings", (20, 2, 1)),
    ("contentsettings", "Content settings", (2, 1)),
    ("pvrsettings", "PVR settings", (2, 1)),
    ("systemsettings", "System settings", (2, 1)),
    ("mediasettings", "Media settings", (2, 1)),
    ("interfacesettings", "Interface settings", (2, 1)),
    ("playersettings", "Player settings", (2, 1)),
    ("servicesettings", "Service settings", (2, 1)),
    ("skinsettings", "Skin settings", (2, 1)),
    ("gamesettings", "Game settings", (2, 1)),
    ("profiles", "Profiles", (2, 1)),
    ("videoosd", "Video controls", ()),
    ("musicosd", "Music controls", ()),
    ("numericinput", "Number input", (1,)),
)

# Info dialogs where action buttons (Install, Update, Play, Configure...) are
# navigated via System.CurrentControl while ListItem.* still holds the item metadata.
_INFO_DIALOG_COND = (
    "Window.IsActive(addoninformation)"
    " | Window.IsActive(movieinformation)"
    " | Window.IsActive(musicinformation)"
    " | Window.IsActive(songinformation)"
)

_ACTIVE_OVERLAY_COND = (
    "Player.HasMedia"
    " | Window.IsActive(notification)"
    " | Window.IsActive(progressdialog)"
    " | Window.IsActive(extendedprogressdialog)"
    " | Window.IsActive(busydialog)"
    " | Window.IsActive(virtualkeyboard)"
    " | Window.IsActive(numericinput)"
    " | Window.IsActive(sliderdialog)"
    " | Window.IsActive(volumebar)"
    " | Window.IsActive(addoninformation)"
    " | Window.IsActive(movieinformation)"
    " | Window.IsActive(musicinformation)"
    " | Window.IsActive(songinformation)"
)

_VOLUME_FALLBACK_TICKS = 10
_BUSY_ANNOUNCE_DELAY_SEC = 0.8


class KodiStateProvider(Protocol):
    def get_info_label(self, label: str) -> str: ...
    def get_cond_visibility(self, cond: str) -> bool: ...


class KodiReader:
    """Polls Kodi infolabels and emits crisp, natural screen reader announcements."""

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

        self._tick = 0
        self._last_fast_sig: tuple[str, ...] = ()
        self._last_window = ""
        self._last_focus_key: tuple[str, ...] = ()
        self._last_dialog_sig = ""
        self._last_notification_sig = ""
        self._last_progress_value: int | None = None
        self._last_progress_time = 0.0
        self._busy_since: float | None = None
        self._busy_announced = False
        self._last_keyboard_text = ""
        self._last_numeric_text = ""
        self._last_playback_state = ""
        self._last_seeking = False
        self._last_volume_sig = ""
        self._last_slider_text = ""
        self._last_slider_open = False
        self._last_empty_win = ""

    def update_settings(self, settings: ReaderSettings) -> None:
        self._settings = settings

    def reset(self) -> None:
        self._tick = 0
        self._last_fast_sig = ()
        self._last_window = ""
        self._last_focus_key = ()
        self._last_dialog_sig = ""
        self._last_notification_sig = ""
        self._last_progress_value = None
        self._last_progress_time = 0.0
        self._busy_since = None
        self._busy_announced = False
        self._last_keyboard_text = ""
        self._last_numeric_text = ""
        self._last_playback_state = ""
        self._last_seeking = False
        self._last_volume_sig = ""
        self._last_slider_text = ""
        self._last_slider_open = False
        self._last_empty_win = ""

    def _raw_info(self, expr: str) -> str:
        return self._provider.get_info_label(expr) or ""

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

    def _resolve_item_label(self, raw_item: str) -> tuple[str, bool]:
        """Return (label, is_parent_folder) with robust parent folder detection."""
        cleaned = format_friendly_label(raw_item)
        if cleaned == "Parent folder":
            return "Parent folder", True
        # Kodi sometimes leaves ListItem.Label empty on the '..' parent row
        if not cleaned or raw_item.strip() in (".", ".."):
            if self._vis("ListItem.IsParentFolder"):
                return "Parent folder", True
        if self._vis("ListItem.IsParentFolder"):
            return "Parent folder", True
        return cleaned, False

    def _read_dialog_announcement(self) -> tuple[str, str]:
        """Return (signature, announcement) for an active special dialog."""
        if not self._settings.speak_dialog_body:
            return "", ""

        # Rich Add-on Information dialog (Install / Update / Configure / Uninstall...)
        if self._vis("Window.IsActive(addoninformation)"):
            name = self._info("ListItem.AddonName") or self._info("ListItem.Label") or "Add-on information"
            version = self._info("ListItem.AddonVersion")
            creator = self._info("ListItem.AddonCreator")
            summary = self._info("ListItem.AddonSummary")
            status = self._info("ListItem.Property(Addon.Status)")
            upd = self._info("ListItem.Property(Addon.ValidUpdateVersion)")
            upd_text = f"Update available {upd}" if upd else ""
            ver_text = f"version {version}" if version else ""
            author_text = f"by {creator}" if creator else ""
            sig = f"addoninformation:{name}:{version}:{status}:{upd}"
            return sig, join_parts(name, ver_text, author_text, status, upd_text, summary)

        # Movie / Video / Music / Song info dialogs
        if self._vis("Window.IsActive(movieinformation)"):
            title = self._info("ListItem.Title") or self._info("ListItem.Label") or "Info"
            year = self._info("ListItem.Year")
            rating = self._info("ListItem.Rating")
            plot = self._info("ListItem.Plot")
            sig = f"movieinformation:{title}:{year}"
            return sig, join_parts(title, year, rating, plot)

        if self._vis("Window.IsActive(musicinformation)") or self._vis("Window.IsActive(songinformation)"):
            title = self._info("ListItem.Title") or self._info("ListItem.Label") or "Music info"
            artist = self._info("ListItem.Artist")
            album = self._info("ListItem.Album")
            sig = f"musicinformation:{title}:{artist}"
            return sig, join_parts(title, artist, album)

        for win_name, fallback, heading_ids, body_ids in _TEXT_DIALOGS:
            if self._vis(f"Window.IsActive({win_name})"):
                heading = self._first_non_empty(heading_ids) or fallback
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

        for win_name, fallback, heading_ids in _SIMPLE_DIALOGS:
            if self._vis(f"Window.IsActive({win_name})"):
                heading = self._first_non_empty(heading_ids) or fallback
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

    def _check_progress_and_busy(self, now: float) -> None:
        if self._settings.speak_progress:
            prog_active = self._vis("Window.IsActive(progressdialog)") or self._vis(
                "Window.IsActive(extendedprogressdialog)"
            )
            if not prog_active:
                self._last_progress_value = None
                self._last_progress_time = 0.0
            else:
                percent = format_progress(self._info("System.Progressbar"))
                if percent is not None:
                    interval = max(1.0, float(self._settings.progress_interval_sec))
                    changed = self._last_progress_value != percent
                    due = (now - self._last_progress_time) >= interval or percent in (0, 100)
                    if changed and due:
                        self._last_progress_value = percent
                        self._last_progress_time = now
                        heading = self._info("Control.GetLabel(1)")
                        line = self._info("Control.GetLabel(2)") or self._info("Control.GetLabel(9)")
                        self._speak(join_parts(heading, line, f"{percent} percent"), interrupt=False)

        if self._vis("Window.IsActive(busydialog)"):
            if self._busy_since is None:
                self._busy_since = now
            elif not self._busy_announced and (now - self._busy_since) >= _BUSY_ANNOUNCE_DELAY_SEC:
                self._busy_announced = True
                self._speak("Working", interrupt=False)
        else:
            self._busy_since = None
            self._busy_announced = False

    def _check_keyboard_and_numeric(self) -> bool:
        vk_active = self._vis("Window.IsActive(virtualkeyboard)")
        if self._settings.speak_keyboard_text:
            if vk_active:
                current = clean_kodi_text(self._raw_info("Control.GetLabel(312)"))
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
        return vk_active

    def _check_slider(self) -> bool:
        if not self._vis("Window.IsActive(sliderdialog)"):
            self._last_slider_open = False
            self._last_slider_text = ""
            return False

        value = self._info("Control.GetLabel(11)") or self._info("Control.GetLabel(12)")
        if not self._last_slider_open:
            self._last_slider_open = True
            self._last_slider_text = value
            heading = self._info("Control.GetLabel(10)") or self._info("Control.GetLabel(1)") or "Slider"
            self._speak(join_parts(heading, value), interrupt=True)
            return True

        if value and value != self._last_slider_text:
            self._last_slider_text = value
            self._speak(value, interrupt=True)
        return True

    def _check_volume(self) -> None:
        if not self._settings.speak_volume:
            return
        muted = self._vis("Player.Muted")
        volume = self._info("Player.Volume")
        sig = f"{muted}:{volume}"
        if self._last_volume_sig and sig != self._last_volume_sig:
            if self._vis("Window.IsActive(volumebar)") or muted != self._last_volume_sig.startswith("True"):
                msg = "Muted" if muted else join_parts("Volume", volume)
                self._speak(msg, interrupt=True)
        self._last_volume_sig = sig

    def _check_playback(self) -> str:
        announced_title = ""
        if not self._settings.speak_playback:
            return announced_title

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
                self._last_playback_state = sig
                if state == "paused":
                    self._speak(join_parts("Paused", title), interrupt=False)
                    announced_title = title
                elif state == "playing":
                    self._speak(join_parts("Playing", title), interrupt=False)
                    announced_title = title

            if self._settings.speak_seek_status:
                seeking = self._vis("Player.Seeking")
                if seeking and not self._last_seeking:
                    cur_time = self._info("Player.Time")
                    if cur_time:
                        self._speak(f"Seeking {cur_time}", interrupt=True)
                self._last_seeking = seeking
        elif self._last_playback_state:
            self._last_playback_state = ""
            self._last_seeking = False
            self._speak("Stopped", interrupt=False)
        return announced_title

    def _item_state_text(self, item_label: str, is_parent: bool) -> str:
        if is_parent or not item_label:
            return ""
        parts: list[str] = []
        if self._settings.speak_folder_type and self._vis("ListItem.IsFolder"):
            if "folder" not in item_label.lower():
                parts.append("folder")
        if self._settings.speak_item_state:
            broken = self._info("ListItem.Property(Addon.Broken)")
            if broken:
                parts.append("Broken")
            status = self._info("ListItem.Property(Addon.Status)")
            if status:
                parts.append(status)
            play_count = self._info("ListItem.PlayCount")
            if play_count.isdigit() and int(play_count) > 0:
                parts.append("Watched")
        return join_parts(*parts)

    def _build_focus_text(
        self,
        ctrl_id: str,
        ctrl_label: str,
        raw_item: str,
        cur_item: str,
        *,
        in_info_dialog: bool = False,
    ) -> tuple[tuple[str, ...], str, str]:
        if in_info_dialog:
            # Inside Add-on Info / Movie Info / Music Info dialogs, always speak
            # the focused action button (Install, Update, Configure, Play...)!
            text = ctrl_label
            key = ("info", ctrl_id, ctrl_label)
            return key, text, ""

        item_label, is_parent = self._resolve_item_label(raw_item)
        item_label2 = (
            self._info("ListItem.Label2")
            if (self._settings.speak_label2 and not is_parent)
            else ""
        )
        item_state = self._item_state_text(item_label, is_parent)
        num_items = self._info("Container.NumItems") if item_label else ""
        folder = self._info("Container.FolderName") if item_label else ""

        primary = item_label or ctrl_label
        secondary = ""
        if not is_parent and item_label and ctrl_label and ctrl_label.lower() != item_label.lower():
            if len(ctrl_label) <= 40 and item_label.lower() not in ctrl_label.lower():
                secondary = item_label2 or ctrl_label
            else:
                secondary = item_label2
        else:
            secondary = item_label2

        pos = ""
        if self._settings.speak_list_count and item_label:
            pos = format_list_position(cur_item, num_items)

        text = join_parts(primary, secondary, item_state, pos)
        key = (ctrl_id, primary, secondary, item_state, cur_item, num_items, folder)
        return key, text, item_label

    def poll(self) -> None:
        """Perform a single UI state poll tick with a minimal idle fast path."""
        if not self._settings.enabled:
            return

        self._tick += 1
        overlay_active = self._vis(_ACTIVE_OVERLAY_COND)

        raw_window = self._raw_info("System.CurrentWindow")
        raw_ctrl_id = self._raw_info("System.CurrentControlID")
        raw_ctrl = self._raw_info("System.CurrentControl")
        raw_item = self._raw_info("ListItem.Label")
        raw_cur_item = self._raw_info("Container.CurrentItem")

        # Include IsParentFolder in fast-path ONLY when item label is blank or '..'
        parent_hint = ""
        if not raw_item.strip() or raw_item.strip() in (".", ".."):
            parent_hint = "P" if self._vis("ListItem.IsParentFolder") else ""

        fast_sig = (raw_window, raw_ctrl_id, raw_ctrl, raw_item, raw_cur_item, parent_hint)

        if not overlay_active and fast_sig == self._last_fast_sig:
            if self._settings.speak_volume and self._tick % _VOLUME_FALLBACK_TICKS == 0:
                self._check_volume()
            self._last_notification_sig = ""
            self._last_progress_value = None
            self._busy_since = None
            self._busy_announced = False
            self._last_keyboard_text = ""
            self._last_numeric_text = ""
            self._last_slider_open = False
            self._last_slider_text = ""
            if self._last_playback_state:
                self._last_playback_state = ""
                self._last_seeking = False
                if self._settings.speak_playback:
                    self._speak("Stopped", interrupt=False)
            return

        self._last_fast_sig = fast_sig
        now = self._clock()
        announced_title = ""
        vk_active = False
        in_info_dialog = False

        if overlay_active:
            self._check_notification()
            self._check_progress_and_busy(now)
            vk_active = self._check_keyboard_and_numeric()
            announced_title = self._check_playback()
            self._check_volume()
            if self._check_slider():
                return
            in_info_dialog = self._vis(_INFO_DIALOG_COND)
        else:
            self._last_notification_sig = ""
            self._last_progress_value = None
            self._busy_since = None
            self._busy_announced = False
            self._last_keyboard_text = ""
            self._last_numeric_text = ""
            self._last_slider_open = False
            self._last_slider_text = ""
            if self._last_playback_state:
                self._last_playback_state = ""
                self._last_seeking = False
                if self._settings.speak_playback:
                    self._speak("Stopped", interrupt=False)
            if self._settings.speak_volume and self._tick % _VOLUME_FALLBACK_TICKS == 0:
                self._check_volume()

        window_name = clean_kodi_text(raw_window)
        ctrl_id = clean_kodi_text(raw_ctrl_id)
        ctrl_label = format_friendly_label(raw_ctrl)
        cur_item = clean_kodi_text(raw_cur_item)

        window_announcement = ""
        if window_name and window_name != self._last_window:
            self._last_window = window_name
            self._last_focus_key = ()
            self._last_empty_win = ""
            folder_name = self._info("Container.FolderName")
            window_announcement = join_parts(window_name, folder_name)

        dialog_sig, dialog_text = self._read_dialog_announcement()
        if dialog_sig != self._last_dialog_sig:
            self._last_dialog_sig = dialog_sig
            if dialog_text:
                window_announcement = join_parts(dialog_text, window_announcement)
                self._last_focus_key = ()

        focus_key, focus_text, item_label = self._build_focus_text(
            ctrl_id,
            ctrl_label,
            raw_item,
            cur_item,
            in_info_dialog=in_info_dialog,
        )
        focus_changed = focus_key != self._last_focus_key
        if focus_changed:
            self._last_focus_key = focus_key

        if vk_active and not window_announcement:
            if focus_changed and self._settings.speak_keyboard_keys and ctrl_label:
                self._speak(ctrl_label, interrupt=True)
            return

        # Announce empty list/folder once when no focus text is available
        if not focus_text and not in_info_dialog and window_name:
            num_items = self._info("Container.NumItems")
            if num_items == "0" and self._last_empty_win != window_name:
                self._last_empty_win = window_name
                focus_text = "Empty"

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
                and item_label
                and item_label.lower() == announced_title.lower()
            ):
                return
            self._speak(focus_text, interrupt=self._settings.interrupt_on_focus)

    def announce_current_window(self) -> None:
        window_name = self._info("System.CurrentWindow")
        folder = self._info("Container.FolderName")
        ctrl_id = self._info("System.CurrentControlID")
        ctrl_label = format_friendly_label(self._info("System.CurrentControl"))
        raw_item = self._raw_info("ListItem.Label")
        cur_item = self._info("Container.CurrentItem")
        in_info_dialog = self._vis(_INFO_DIALOG_COND)
        focus_key, focus_text, _ = self._build_focus_text(
            ctrl_id, ctrl_label, raw_item, cur_item, in_info_dialog=in_info_dialog
        )
        self._last_focus_key = focus_key
        msg = join_parts(window_name, folder, focus_text) or "Unknown window"
        self._speak(msg, interrupt=True)

    def announce_extra_info(self) -> None:
        ep_tag = format_episode_tag(
            self._info("ListItem.Season"),
            self._info("ListItem.Episode"),
        )
        upd = self._info("ListItem.Property(Addon.ValidUpdateVersion)")
        upd_text = f"Update available {upd}" if upd else ""
        parts = [
            self._info("ListItem.AddonName") or self._info("ListItem.Label"),
            self._info("ListItem.AddonVersion"),
            self._info("ListItem.AddonCreator"),
            self._info("ListItem.AddonType"),
            self._info("ListItem.AddonSize"),
            self._info("ListItem.Property(Addon.Status)"),
            upd_text,
            self._info("ListItem.AddonSummary") or self._info("ListItem.Property(Addon.Summary)"),
            self._info("ListItem.AddonDescription") or self._info("ListItem.Property(Addon.Description)"),
            self._info("ListItem.AddonDisclaimer"),
            self._info("ListItem.TVShowTitle"),
            ep_tag,
            self._info("ListItem.Year"),
            self._info("ListItem.Duration"),
            self._info("ListItem.Genre"),
            self._info("ListItem.Rating"),
            self._info("ListItem.Artist"),
            self._info("ListItem.Album"),
            self._info("ListItem.Size"),
            self._info("ListItem.Date"),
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
