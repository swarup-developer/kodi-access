"""Ultra-fast Kodi UI state observer covering all Kodi 21 Estuary screens.

Highlights:
- Minimal idle fast path (5 string reads + 1 combined visibility gate).
- Smart focus-vs-button detection: when focus moves to an action button (e.g.,
  OK/Cancel/New folder in File Browser, sideblade buttons, or Add-on Info
  Install/Update/Configure/Uninstall), reads the button instead of the stale
  underlying ``ListItem.Label``.
- Rock-solid parent folder detection (``ListItem.IsParentFolder`` and ``..``).
- Verified Kodi 21 window names and Estuary XML control IDs (zero log errors).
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
    format_friendly_path,
    format_list_position,
    format_progress,
    join_parts,
    looks_masked,
    strip_kodi_markup,
)

# Verified Kodi 21 text dialogs: (window_name, fallback_title, heading_ids, body_ids)
_TEXT_DIALOGS: tuple[tuple[str, str, tuple[int, ...], tuple[int, ...]], ...] = (
    ("yesnodialog", "Yes or no", (1,), (9, 401, 402)),
    ("okdialog", "Dialog", (1,), (9, 401, 402)),
    ("textviewer", "Text viewer", (1,), (5, 11)),
)

# Verified Kodi 21 simple dialogs & settings windows
_SIMPLE_DIALOGS: tuple[tuple[str, str, tuple[int, ...]], ...] = (
    ("contextmenu", "Context menu", (1,)),
    ("selectdialog", "Select", (1,)),
    ("shutdownmenu", "Power menu", (1,)),
    ("addonsettings", "Add-on settings", (2, 1)),
    ("contentsettings", "Content settings", (2, 1)),
    ("pvrsettings", "PVR settings", (2, 1)),
    ("pvrtimersetting", "Timer settings", (2, 1)),
    ("systemsettings", "System settings", (2, 1)),
    ("mediasettings", "Media settings", (2, 1)),
    ("interfacesettings", "Interface settings", (2, 1)),
    ("playersettings", "Player settings", (2, 1)),
    ("servicesettings", "Service settings", (2, 1)),
    ("skinsettings", "Skin settings", (2, 1)),
    ("gamesettings", "Game settings", (2, 1)),
    ("gameadvancedsettings", "Advanced game settings", (2, 1)),
    ("profilesettings", "Profile settings", (2, 1)),
    ("peripheralsettings", "Input settings", (2, 1)),
    ("locksettings", "Lock settings", (2, 1)),
    ("libexportsettings", "Library export", (2, 1)),
    ("infoprovidersettings", "Scraper settings", (2, 1)),
    ("profiles", "Profiles", (2, 1)),
    ("favouritesbrowser", "Favourites", (1,)),
    ("systeminfo", "System information", (2,)),
    ("eventlog", "Event log", (2,)),
    ("loginscreen", "Login", (2,)),
    ("screencalibration", "Screen calibration", ()),
    ("osdvideosettings", "Video settings", (2, 1)),
    ("osdaudiosettings", "Audio settings", (2, 1)),
    ("osdsubtitlesettings", "Subtitle settings", (2, 1)),
    ("osdcmssettings", "Color management", (2, 1)),
    ("videobookmarks", "Bookmarks", (1,)),
    ("playerprocessinfo", "Player info", (1,)),
    ("dialogcolorpicker", "Color picker", (1,)),
    ("videoosd", "Video controls", ()),
    ("musicosd", "Music controls", ()),
    ("gameosd", "Game controls", ()),
    ("fullscreeninfo", "Now playing info", ()),
    ("numericinput", "Number input", (1,)),
)

# Modal/settings dialogs where System.CurrentControl should always be preferred
# over any stale ListItem.Label from the underlying window.
_CONTROL_FOCUS_DIALOG_COND = (
    "Window.IsActive(addoninformation)"
    " | Window.IsActive(movieinformation)"
    " | Window.IsActive(musicinformation)"
    " | Window.IsActive(songinformation)"
    " | Window.IsActive(pictureinfo)"
    " | Window.IsActive(pvrguideinfo)"
    " | Window.IsActive(pvrrecordinginfo)"
    " | Window.IsActive(yesnodialog)"
    " | Window.IsActive(okdialog)"
    " | Window.IsActive(contextmenu)"
    " | Window.IsActive(shutdownmenu)"
    " | Window.IsActive(addonsettings)"
)

_INFO_DIALOG_COND = _CONTROL_FOCUS_DIALOG_COND

_FULLSCREEN_PLAYER_COND = (
    "Window.IsActive(fullscreenvideo)"
    " | Window.IsActive(fullscreenlivetv)"
    " | Window.IsActive(fullscreenradio)"
    " | Window.IsActive(visualisation)"
)

_OSD_DIALOG_COND = (
    "Window.IsActive(videoosd)"
    " | Window.IsActive(musicosd)"
    " | Window.IsActive(gameosd)"
)

# Kodi 21 Estuary VideoOSD.xml / MusicOSD.xml use icon-only buttons with empty <label>
_OSD_BUTTON_LABELS: dict[str, str] = {
    "600": "Previous",
    "601": "Rewind",
    "602": "Play or Pause",
    "603": "Stop",
    "606": "Fast forward",
    "607": "Next",
    "608": "Record",
    "804": "Video menu",
    "70040": "Channels",
    "70041": "TV Guide",
    "70042": "Video playlist",
    "70043": "Info",
    "70044": "Bookmarks",
    "70045": "Teletext",
    "70046": "Subtitles",
    "70047": "3D settings",
    "70048": "Settings",
    "70050": "Radio RDS info",
    "70051": "Music playlist",
    "70052": "Rating",
    "70053": "Repeat",
    "70054": "Shuffle",
    "70055": "Lyrics",
    "87": "Seek bar",
}

_ACTIVE_OVERLAY_COND = (
    "Player.HasMedia"
    " | Window.IsActive(fullscreenvideo)"
    " | Window.IsActive(fullscreenlivetv)"
    " | Window.IsActive(fullscreenradio)"
    " | Window.IsActive(visualisation)"
    " | Window.IsActive(videoosd)"
    " | Window.IsActive(musicosd)"
    " | Window.IsActive(gameosd)"
    " | Window.IsActive(notification)"
    " | Window.IsActive(progressdialog)"
    " | Window.IsActive(extendedprogressdialog)"
    " | Window.IsActive(busydialog)"
    " | Window.IsActive(busydialognocancel)"
    " | Window.IsActive(virtualkeyboard)"
    " | Window.IsActive(numericinput)"
    " | Window.IsActive(sliderdialog)"
    " | Window.IsActive(volumebar)"
    " | Window.IsActive(filebrowser)"
    " | " + _CONTROL_FOCUS_DIALOG_COND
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
        self._prev_ctrl_sig: tuple[str, str] = ("", "")
        self._prev_item_sig: tuple[str, str] = ("", "")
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
        self._prev_ctrl_sig = ("", "")
        self._prev_item_sig = ("", "")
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
        if self._vis("ListItem.IsParentFolder"):
            return "Parent folder", True
        return cleaned, False

    def _read_dialog_announcement(self) -> tuple[str, str]:
        """Return (signature, announcement) for an active special dialog."""
        if not self._settings.speak_dialog_body:
            return "", ""

        if self._vis("Window.IsActive(addoninformation)"):
            name = (
                self._info("ListItem.AddonName")
                or self._info("ListItem.Label")
                or "Add-on information"
            )
            version = self._info("ListItem.AddonVersion")
            creator = self._info("ListItem.AddonCreator")
            summary = self._info("ListItem.AddonSummary")
            status = self._info("ListItem.Property(Addon.Status)")
            upd = self._info("ListItem.Property(Addon.ValidUpdateVersion)")
            ver_text = f"version {version}" if version else ""
            author_text = f"by {creator}" if creator else ""
            upd_text = f"Update available {upd}" if upd else ""
            sig = f"addoninformation:{name}:{version}:{status}:{upd}"
            return sig, join_parts(name, ver_text, author_text, status, upd_text, summary)

        if self._vis("Window.IsActive(movieinformation)") or self._vis(
            "Window.IsActive(pvrrecordinginfo)"
        ):
            title = self._info("ListItem.Title") or self._info("ListItem.Label") or "Info"
            year = self._info("ListItem.Year")
            rating = self._info("ListItem.Rating")
            plot = self._info("ListItem.Plot")
            sig = f"movieinformation:{title}:{year}"
            return sig, join_parts(title, year, rating, plot)

        if self._vis("Window.IsActive(musicinformation)") or self._vis(
            "Window.IsActive(songinformation)"
        ):
            title = self._info("ListItem.Title") or self._info("ListItem.Label") or "Music info"
            artist = self._info("ListItem.Artist")
            album = self._info("ListItem.Album")
            sig = f"musicinformation:{title}:{artist}"
            return sig, join_parts(title, artist, album)

        if self._vis("Window.IsActive(pvrguideinfo)"):
            title = self._info("ListItem.Title") or self._info("ListItem.Label") or "Program info"
            channel = self._info("ListItem.ChannelName")
            start = self._info("ListItem.StartTime")
            sig = f"pvrguideinfo:{title}:{channel}:{start}"
            return sig, join_parts(title, channel, start)

        if self._vis("Window.IsActive(pictureinfo)"):
            title = self._info("ListItem.Label") or "Picture info"
            res = self._info("ListItem.PictureResolution")
            sig = f"pictureinfo:{title}:{res}"
            return sig, join_parts(title, res)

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

        if self._vis("Window.IsActive(filebrowser)"):
            heading = self._info("Control.GetLabel(411)") or self._info("Control.GetLabel(1)") or "File browser"
            path = self._info("Control.GetLabel(412)")
            sig = f"filebrowser:{heading}:{path}"
            return sig, join_parts(heading, path)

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
            std_prog = self._vis("Window.IsActive(progressdialog)")
            ext_prog = not std_prog and self._vis("Window.IsActive(extendedprogressdialog)")
            if not std_prog and not ext_prog:
                self._last_progress_value = None
                self._last_progress_time = 0.0
            else:
                percent = format_progress(self._info("System.Progressbar"))
                if percent is None and ext_prog:
                    percent = format_progress(self._info("Control.GetLabel(32)"))
                if percent is not None:
                    interval = max(1.0, float(self._settings.progress_interval_sec))
                    changed = self._last_progress_value != percent
                    due = (now - self._last_progress_time) >= interval or percent in (0, 100)
                    if changed and due:
                        self._last_progress_value = percent
                        self._last_progress_time = now
                        if ext_prog:
                            # Estuary DialogExtendedProgressBar.xml uses IDs 30/31/32
                            heading = self._info("Control.GetLabel(30)") or self._info(
                                "Control.GetLabel(1)"
                            )
                            line = self._info("Control.GetLabel(31)")
                        else:
                            heading = self._info("Control.GetLabel(1)")
                            line = self._info("Control.GetLabel(2)") or self._info(
                                "Control.GetLabel(9)"
                            )
                        self._speak(join_parts(heading, line, f"{percent} percent"), interrupt=False)

        busy = self._vis("Window.IsActive(busydialog)") or self._vis(
            "Window.IsActive(busydialognocancel)"
        )
        if busy:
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
                current = strip_kodi_markup(self._raw_info("Control.GetLabel(312)"))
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
            heading = (
                self._info("Control.GetLabel(10)")
                or self._info("Control.GetLabel(1)")
                or "Slider"
            )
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
            if self._vis("Window.IsActive(volumebar)") or muted != self._last_volume_sig.startswith(
                "True"
            ):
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
        if is_parent or not item_label or self._settings.brief_mode:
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

    def _is_button_focus(
        self,
        ctrl_id: str,
        ctrl_label: str,
        raw_item: str,
        cur_item: str,
        *,
        in_info_dialog: bool,
        in_filebrowser: bool,
    ) -> bool:
        """Return True when focus is on a button/control rather than a list item."""
        if in_info_dialog:
            return True
        if in_filebrowser and self._vis("ControlGroup(9000).HasFocus(0)"):
            return True
        if not ctrl_label:
            return False
        item_sig = (raw_item, cur_item)
        # If the user moved to a different control ID & label while ListItem stayed
        # frozen on the previous list entry, prioritize the newly focused button.
        prev_ctrl_id, prev_ctrl_label = self._prev_ctrl_sig
        if (
            prev_ctrl_id
            and ctrl_id != prev_ctrl_id
            and ctrl_label != prev_ctrl_label
            and item_sig == self._prev_item_sig
            and bool(raw_item.strip())
        ):
            return True
        return False

    def _build_focus_text(
        self,
        ctrl_id: str,
        ctrl_label: str,
        raw_item: str,
        cur_item: str,
        *,
        in_info_dialog: bool = False,
        in_filebrowser: bool = False,
    ) -> tuple[tuple[str, ...], str, str]:
        if self._is_button_focus(
            ctrl_id,
            ctrl_label,
            raw_item,
            cur_item,
            in_info_dialog=in_info_dialog,
            in_filebrowser=in_filebrowser,
        ):
            text = ctrl_label
            if self._settings.speak_setting_help and self._vis("Window.IsActive(addonsettings)"):
                text = join_parts(ctrl_label, self._info("Control.GetLabel(6)"))
            key = ("ctrl", ctrl_id, ctrl_label)
            return key, text, ""

        item_label, is_parent = self._resolve_item_label(raw_item)
        # Rich PVR channel & EPG formatting when channel metadata is present
        chan_num = (
            self._info("ListItem.ChannelNumberLabel")
            if (self._settings.speak_pvr_details and not is_parent)
            else ""
        )
        if chan_num:
            chan_name = self._info("ListItem.ChannelName") or item_label
            prog_title = self._info("ListItem.Title")
            start_t = self._info("ListItem.StartTime")
            end_t = self._info("ListItem.EndTime")
            time_range = f"{start_t} to {end_t}" if start_t and end_t else start_t
            num_items = self._info("Container.NumItems")
            pos = (
                format_list_position(cur_item, num_items)
                if (self._settings.speak_list_count and not self._settings.brief_mode)
                else ""
            )
            text = join_parts(f"Channel {chan_num}", chan_name, prog_title, time_range, pos)
            key = ("pvr", ctrl_id, chan_num, chan_name, prog_title, time_range, cur_item, num_items)
            return key, text, chan_name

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
        if self._settings.speak_list_count and not self._settings.brief_mode and item_label:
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
        in_filebrowser = False
        in_osd = False
        in_fullscreen_player = False

        if overlay_active:
            self._check_notification()
            self._check_progress_and_busy(now)
            vk_active = self._check_keyboard_and_numeric()
            announced_title = self._check_playback()
            self._check_volume()
            if self._check_slider():
                return
            in_info_dialog = self._vis(_INFO_DIALOG_COND)
            in_filebrowser = self._vis("Window.IsActive(filebrowser)")
            in_osd = self._vis(_OSD_DIALOG_COND)
            in_fullscreen_player = self._vis(_FULLSCREEN_PLAYER_COND)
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
            self._prev_ctrl_sig = ("", "")
            self._prev_item_sig = ("", "")
            self._last_empty_win = ""
            if in_fullscreen_player and not in_osd:
                # Don't announce stale underlying folder names when entering fullscreen playback
                window_announcement = ""
            elif self._vis("Window.IsActive(weather)"):
                weather_summary = join_parts(
                    self._info("Weather.Location"),
                    self._info("Weather.Conditions"),
                    self._info("Weather.Temperature"),
                )
                window_announcement = join_parts(window_name, weather_summary)
            else:
                folder_name = self._info("Container.FolderName")
                window_announcement = join_parts(window_name, folder_name)

        dialog_sig, dialog_text = self._read_dialog_announcement()
        if dialog_sig != self._last_dialog_sig:
            self._last_dialog_sig = dialog_sig
            self._prev_ctrl_sig = ("", "")
            self._prev_item_sig = ("", "")
            if dialog_text:
                # Speak the active dialog heading/body directly without appending stale background window name
                window_announcement = dialog_text
                self._last_focus_key = ()

        # Dedicated VideoOSD / MusicOSD handling: Estuary icon buttons have empty labels
        if in_osd and not in_info_dialog:
            osd_label = ctrl_label or _OSD_BUTTON_LABELS.get(ctrl_id, "")
            if osd_label:
                if ctrl_id == "601" and self._vis("Player.Paused"):
                    osd_label = "Play"
                elif ctrl_id == "606" and self._vis("Player.Paused"):
                    osd_label = "Play"
                elif ctrl_id == "608" and self._vis("PVR.IsRecordingPlayingChannel"):
                    osd_label = "Stop recording"
            osd_key = ("osd", ctrl_id, osd_label)
            if osd_key != self._last_focus_key:
                self._last_focus_key = osd_key
                if window_announcement and osd_label:
                    self._speak(join_parts(window_announcement, osd_label), interrupt=True)
                elif osd_label:
                    self._speak(osd_label, interrupt=True)
                elif window_announcement:
                    self._speak(window_announcement, interrupt=True)
            elif window_announcement:
                self._speak(window_announcement, interrupt=True)
            return

        # Fullscreen media player without OSD or modal dialog: suppress stale
        # background channel/list items completely!
        if (
            in_fullscreen_player
            and not in_info_dialog
            and not in_filebrowser
            and not dialog_sig
        ):
            self._last_focus_key = ("fullscreen",)
            return

        focus_key, focus_text, item_label = self._build_focus_text(
            ctrl_id,
            ctrl_label,
            raw_item,
            cur_item,
            in_info_dialog=in_info_dialog,
            in_filebrowser=in_filebrowser,
        )
        self._prev_ctrl_sig = (ctrl_id, ctrl_label)
        self._prev_item_sig = (raw_item, cur_item)

        focus_changed = focus_key != self._last_focus_key
        if focus_changed:
            self._last_focus_key = focus_key

        if vk_active and not window_announcement:
            if focus_changed and self._settings.speak_keyboard_keys and ctrl_label:
                self._speak(ctrl_label, interrupt=True)
            return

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
        in_filebrowser = self._vis("Window.IsActive(filebrowser)")
        focus_key, focus_text, _ = self._build_focus_text(
            ctrl_id,
            ctrl_label,
            raw_item,
            cur_item,
            in_info_dialog=in_info_dialog,
            in_filebrowser=in_filebrowser,
        )
        self._last_focus_key = focus_key
        msg = join_parts(window_name, folder, focus_text) or "Unknown window"
        self._speak(msg, interrupt=True)

    def announce_path(self) -> None:
        window_name = self._info("System.CurrentWindow")
        raw_path = self._raw_info("Container.FolderPath")
        friendly_path = format_friendly_path(raw_path)
        folder = self._info("Container.FolderName")
        pos = format_list_position(
            self._info("Container.CurrentItem"),
            self._info("Container.NumItems"),
        )
        msg = join_parts(window_name, friendly_path or folder, pos) or "No path available"
        self._speak(msg, interrupt=True)

    def announce_datetime(self) -> None:
        sys_time = self._info("System.Time")
        sys_date = self._info("System.Date")
        msg = join_parts(sys_time, sys_date) or time.strftime("%I:%M %p, %A, %B %d").lstrip("0")
        self._speak(msg, interrupt=True)

    announce_time_date = announce_datetime

    def announce_extra_info(self) -> None:
        if self._vis("Window.IsActive(addonsettings)"):
            help_text = self._info("Control.GetLabel(6)")
            if help_text:
                self._speak(help_text, interrupt=True)
                return

        if self._vis("Window.IsActive(weather)"):
            msg = join_parts(
                self._info("Weather.Location"),
                self._info("Weather.Conditions"),
                self._info("Weather.Temperature"),
                self._info("Weather.FanartCode"),
            ) or "No weather details"
            self._speak(msg, interrupt=True)
            return

        ep_tag = format_episode_tag(
            self._info("ListItem.Season"),
            self._info("ListItem.Episode"),
        )
        upd = self._info("ListItem.Property(Addon.ValidUpdateVersion)")
        upd_text = f"Update available {upd}" if upd else ""
        next_title = self._info("ListItem.NextTitle")
        next_text = f"Next, {next_title}" if next_title else ""
        parts = [
            self._info("ListItem.AddonName") or self._info("ListItem.Label"),
            self._info("ListItem.AddonVersion"),
            self._info("ListItem.AddonCreator"),
            self._info("ListItem.AddonType"),
            self._info("ListItem.AddonSize"),
            self._info("ListItem.Property(Addon.Status)"),
            upd_text,
            self._info("ListItem.AddonSummary") or self._info("ListItem.Property(Addon.Summary)"),
            self._info("ListItem.AddonDescription")
            or self._info("ListItem.Property(Addon.Description)"),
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
            next_text,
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
        remaining = self._info("Player.TimeRemaining")
        audio_lang = self._info("VideoPlayer.AudioLanguage")
        subs_on = self._vis("VideoPlayer.SubtitlesEnabled")
        subs_lang = self._info("VideoPlayer.SubtitleLanguage") if subs_on else ""
        time_part = f"{cur_time} of {duration}" if cur_time and duration else cur_time
        rem_part = f"{remaining} remaining" if remaining else ""
        audio_part = f"audio {audio_lang}" if audio_lang else ""
        subs_part = f"subtitles {subs_lang}" if subs_lang else ""
        msg = join_parts(state, title, time_part, rem_part, audio_part, subs_part)
        self._speak(msg, interrupt=True)
