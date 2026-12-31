"""Kodi service entrypoint: screen reader, Access Hub, reminders, subtitles & hot-reload updater."""

from __future__ import annotations

import importlib
import logging
import os
import sys
import threading
import time

_LIB_DIR = os.path.dirname(os.path.abspath(__file__))
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

import xbmc  # type: ignore[import-not-found]
import xbmcaddon  # type: ignore[import-not-found]
import xbmcvfs  # type: ignore[import-not-found]

import __init__ as pkg_meta
from access_hub import open_access_hub, open_accessible_player
from addon_manager import open_addon_manager
from audio_description import AudioDescriptionPreferer
from audio_ducker import AudioDucker
from backends.manager import SpeechManager
from channel_finder import ChannelEntry, open_channel_search, play_channel
from epg_reminders import pop_due_reminders
from keymap_manager import install_keymap, remove_keymap
from reader import KodiReader
from settings import load_settings
from sounds import SoundPlayer
from subtitle_reader import SmartSubtitleReader
from updater import (
    download_and_install_update,
    fetch_latest_release,
    format_whats_new,
    should_check_now,
)
from window_focus import WindowFocusWatcher

ADDON_ID = "service.kodi.orca"
HELP_TEXT = (
    "Screen reader shortcuts. "
    "Control Shift H opens Access Hub. "
    "Control Shift M opens Media Player. "
    "Control Shift G searches Live TV channels. "
    "Control Shift A opens Add-on Manager. "
    "F12 toggles speech. "
    "Shift F12 repeats last message. "
    "Alt F12 reads item details. "
    "Control F12 opens settings. "
    "Control Shift W reads window and position. "
    "Control Shift P reads current folder path. "
    "Control Shift T reads playback status. "
    "Control Shift D or C reads time and date. "
    "Control Shift B reads active speech backend. "
    "Control Shift V toggles brief or verbose speech. "
    "Control Shift I reads status. "
    "Alt Shift Plus or Minus adjusts speech rate. "
    "Control Shift S stops speech. "
    "Control Shift U checks for updates. "
    "Control Shift R restarts screen reader. "
    "Control F1 reads this help."
)

_RELOADABLE_MODULES = (
    "text_utils",
    "settings",
    "keymap_manager",
    "sounds",
    "updater",
    "kodi_rpc",
    "audio_ducker",
    "audio_description",
    "window_focus",
    "diagnostics",
    "stream_health",
    "epg_reminders",
    "subtitle_reader",
    "backup_restore",
    "channel_finder",
    "addon_manager",
    "access_hub",
    "backends.base",
    "backends.orca_backend",
    "backends.speechd_backend",
    "backends.espeak_backend",
    "backends.manager",
    "backends",
    "reader",
    "__init__",
)

_MAX_CONSECUTIVE_POLL_ERRORS = 5
_REMINDER_CHECK_INTERVAL_SEC = 10.0
_SUBTITLE_POLL_INTERVAL_SEC = 0.2


class _KodiLogHandler(logging.Handler):
    _LEVEL_MAP = {
        logging.DEBUG: xbmc.LOGDEBUG,
        logging.INFO: xbmc.LOGINFO,
        logging.WARNING: xbmc.LOGWARNING,
        logging.ERROR: xbmc.LOGERROR,
        logging.CRITICAL: xbmc.LOGFATAL,
    }

    def emit(self, record: logging.LogRecord) -> None:
        try:
            level = self._LEVEL_MAP.get(record.levelno, xbmc.LOGINFO)
            xbmc.log(f"[{ADDON_ID}] {self.format(record)}", level)
        except Exception:
            pass


def _configure_logging(debug: bool) -> None:
    root = logging.getLogger("kodi_orca")
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    if not root.handlers:
        handler = _KodiLogHandler()
        handler.setFormatter(logging.Formatter("%(name)s: %(message)s"))
        root.addHandler(handler)


class _XbmcStateProvider:
    get_info_label = staticmethod(lambda label: xbmc.getInfoLabel(label) or "")
    get_cond_visibility = staticmethod(lambda cond: bool(xbmc.getCondVisibility(cond)))


class KodiOrcaService(xbmc.Monitor):
    def __init__(self) -> None:
        super().__init__()
        self._addon = xbmcaddon.Addon(ADDON_ID)
        self._addon_path = xbmcvfs.translatePath(self._addon.getAddonInfo("path"))
        self._keymaps_dir = xbmcvfs.translatePath("special://userdata/keymaps/")
        self._profile_dir = xbmcvfs.translatePath(
            f"special://userdata/addon_data/{ADDON_ID}/"
        )
        self._update_state_path = os.path.join(self._profile_dir, "update_state.json")
        self._channels_state_path = os.path.join(self._profile_dir, "channels.json")
        self._reminders_path = os.path.join(self._profile_dir, "reminders.json")
        self._health_cache_path = os.path.join(self._profile_dir, "stream_health.json")
        self._iptv_data_dir = xbmcvfs.translatePath(
            "special://userdata/addon_data/pvr.iptvsimple/"
        )
        self._kodi_log_path = xbmcvfs.translatePath("special://logpath/kodi.log")

        self._settings = load_settings(self._addon)
        _configure_logging(self._settings.debug_logging)
        self._logger = logging.getLogger("kodi_orca.service")

        self._version = self._read_current_version()
        self._sounds = SoundPlayer(self._addon_path, enabled=self._settings.play_sounds)
        self._ducker = AudioDucker(
            enabled=self._settings.subtitle_duck_volume,
            preset=self._settings.audio_ducking_preset,
            speech_rate=self._settings.speech_rate,
        )
        self._speech = SpeechManager(
            mode=self._settings.backend,
            rate=self._settings.speech_rate,
            punctuation=self._settings.punctuation,
            on_speech=self._ducker.notify_speech,
            on_stop=self._ducker.release_now,
        )
        self._reader = KodiReader(
            provider=_XbmcStateProvider(),
            speak=self._speech.speak,
            settings=self._settings,
        )
        self._subtitles = SmartSubtitleReader(
            speak=self._speech.speak,
            enabled=self._settings.subtitle_reader,
            duck_volume=self._settings.subtitle_duck_volume,
            use_external_ducker=True,
        )
        self._audio_desc = AudioDescriptionPreferer(
            speak=self._speech.speak,
            enabled=self._settings.auto_audio_description,
        )
        self._focus_watcher = WindowFocusWatcher(
            enabled=self._settings.pause_when_unfocused,
        )
        self._next_ad_check = 0.0
        self._sync_keymap()

        self._update_lock = threading.Lock()
        self._checking_update = False
        self._pending_reload_version: str | None = None
        self._manual_reload_requested = False
        self._consecutive_poll_errors = 0
        self._sleep_deadline: float | None = None
        self._sleep_warned = False
        self._dialog_open = False
        self._next_reminder_check = time.monotonic() + 5.0
        self._next_subtitle_tick = 0.0
        # Always check once shortly after Kodi opens (uses ETag so 304 is instant and free)
        self._startup_check_pending = True
        self._next_update_check = time.monotonic() + 3.0

    def _read_current_version(self) -> str:
        try:
            return pkg_meta.get_version(os.path.join(self._addon_path, "addon.xml"))
        except Exception:
            return pkg_meta.__version__

    def _sync_keymap(self) -> None:
        try:
            if self._settings.auto_install_keymap:
                changed = install_keymap(self._addon_path, self._keymaps_dir)
            else:
                changed = remove_keymap(self._keymaps_dir)
            if changed:
                xbmc.executebuiltin("Action(reloadkeymaps)")
        except Exception as exc:
            self._logger.warning("Keymap sync failed: %s", exc)

    def _schedule_next_update(self) -> None:
        hours = max(1, int(self._settings.update_interval_hours))
        self._next_update_check = time.monotonic() + hours * 3600.0

    def _start_update_check(self, *, manual: bool = False, force: bool = False) -> None:
        if not manual and not force and not should_check_now(
            self._update_state_path, self._settings.update_interval_hours
        ):
            self._schedule_next_update()
            return

        with self._update_lock:
            if self._checking_update:
                if manual:
                    self._speech.speak("Already checking for updates", interrupt=True)
                return
            self._checking_update = True

        self._schedule_next_update()
        if manual:
            self._speech.speak("Checking for updates", interrupt=True)

        thread = threading.Thread(
            target=self._run_update_check,
            args=(manual,),
            name="kodi-orca-updater",
            daemon=True,
        )
        thread.start()

    def _run_update_check(self, manual: bool) -> None:
        try:
            info = fetch_latest_release(
                self._version,
                state_path=self._update_state_path,
            )
            if info is None:
                if manual:
                    self._speech.speak("Already up to date", interrupt=True)
                return

            # Skip version the user explicitly declined with "No" (unless checked manually)
            if not manual:
                from updater import load_update_state

                if load_update_state(self._update_state_path).get("skipped_version") == info.version:
                    return

            self._logger.info("Update found: %s (current %s)", info.version, self._version)
            self._sounds.play("update")

            # Wait patiently on a persistent Yes/No dialog — NEVER install before user confirms!
            self._prompt_update_dialog(info)
        except Exception as exc:
            self._logger.warning("Auto-update failed: %s", exc)
            self._sounds.play("error")
            if manual:
                self._speech.speak("Update failed", interrupt=True)
        finally:
            with self._update_lock:
                self._checking_update = False

    def _prompt_update_dialog(self, info) -> None:
        import xbmcgui  # type: ignore[import-not-found]
        from updater import load_update_state, save_update_state

        whats_new = format_whats_new(info.notes, max_chars=450)
        body_lines = [
            f"Current version: {self._version}",
            f"New version: {info.version}",
        ]
        if whats_new:
            body_lines.append("")
            body_lines.append(f"What's New: {whats_new}")
        body_lines.append("")
        body_lines.append("Install this update now?")
        message = "\n".join(body_lines)

        # Wait for dialog slot if another menu is open
        while True:
            with self._update_lock:
                if not self._dialog_open:
                    self._dialog_open = True
                    break
            if self.waitForAbort(0.5):
                return

        try:
            confirmed = xbmcgui.Dialog().yesno(
                f"Update Available ({info.version})",
                message,
                nolabel="No",
                yeslabel="Yes",
            )
        finally:
            with self._update_lock:
                self._dialog_open = False

        if not confirmed:
            state = load_update_state(self._update_state_path)
            state["skipped_version"] = info.version
            save_update_state(self._update_state_path, state)
            self._speech.speak("Update skipped", interrupt=True)
            return

        # User confirmed Yes -> download, verify SHA-256, install, and hot-reload
        self._speech.speak(f"Downloading version {info.version}", interrupt=False, important=True)
        try:
            new_version = download_and_install_update(
                info,
                self._addon_path,
                current_version=self._version,
            )
        except Exception as exc:
            self._logger.warning("Update install failed: %s", exc)
            self._sounds.play("error")
            self._speech.speak("Update failed", interrupt=True)
            return

        state = load_update_state(self._update_state_path)
        state.pop("skipped_version", None)
        save_update_state(self._update_state_path, state)
        with self._update_lock:
            self._pending_reload_version = new_version

    def _hot_reload_reader(self, new_version: str | None = None) -> None:
        """Restart the screen reader in-process without restarting Kodi."""
        label = f"version {new_version}" if new_version else "current version"
        self._logger.info("Hot-reloading screen reader (%s)", label)

        backup_modules = {name: sys.modules[name] for name in _RELOADABLE_MODULES if name in sys.modules}
        importlib.invalidate_caches()
        try:
            for mod_name in _RELOADABLE_MODULES:
                sys.modules.pop(mod_name, None)

            new_settings_mod = importlib.import_module("settings")
            new_keymap_mod = importlib.import_module("keymap_manager")
            new_sounds_mod = importlib.import_module("sounds")
            new_updater_mod = importlib.import_module("updater")
            new_reminders_mod = importlib.import_module("epg_reminders")
            new_ducker_mod = importlib.import_module("audio_ducker")
            new_ad_mod = importlib.import_module("audio_description")
            new_focus_mod = importlib.import_module("window_focus")
            new_subtitles_mod = importlib.import_module("subtitle_reader")
            new_channels_mod = importlib.import_module("channel_finder")
            new_addons_mod = importlib.import_module("addon_manager")
            new_hub_mod = importlib.import_module("access_hub")
            new_manager_mod = importlib.import_module("backends.manager")
            new_reader_mod = importlib.import_module("reader")
            new_addon = xbmcaddon.Addon(ADDON_ID)
            new_settings = new_settings_mod.load_settings(new_addon)
        except Exception:
            for mod_name in _RELOADABLE_MODULES:
                sys.modules.pop(mod_name, None)
            sys.modules.update(backup_modules)
            raise

        self._subtitles.close()
        self._sounds.play("off")
        self._speech.stop()
        self._speech.close()
        self._ducker.close()

        globals()["load_settings"] = new_settings_mod.load_settings
        globals()["install_keymap"] = new_keymap_mod.install_keymap
        globals()["remove_keymap"] = new_keymap_mod.remove_keymap
        globals()["SoundPlayer"] = new_sounds_mod.SoundPlayer
        globals()["fetch_latest_release"] = new_updater_mod.fetch_latest_release
        globals()["download_and_install_update"] = new_updater_mod.download_and_install_update
        globals()["format_whats_new"] = new_updater_mod.format_whats_new
        globals()["should_check_now"] = new_updater_mod.should_check_now
        globals()["pop_due_reminders"] = new_reminders_mod.pop_due_reminders
        globals()["AudioDucker"] = new_ducker_mod.AudioDucker
        globals()["AudioDescriptionPreferer"] = new_ad_mod.AudioDescriptionPreferer
        globals()["WindowFocusWatcher"] = new_focus_mod.WindowFocusWatcher
        globals()["SmartSubtitleReader"] = new_subtitles_mod.SmartSubtitleReader
        globals()["ChannelEntry"] = new_channels_mod.ChannelEntry
        globals()["play_channel"] = new_channels_mod.play_channel
        globals()["open_channel_search"] = new_channels_mod.open_channel_search
        globals()["open_addon_manager"] = new_addons_mod.open_addon_manager
        globals()["open_access_hub"] = new_hub_mod.open_access_hub
        globals()["open_accessible_player"] = new_hub_mod.open_accessible_player
        globals()["pkg_meta"] = importlib.import_module("__init__")
        globals()["SpeechManager"] = new_manager_mod.SpeechManager
        globals()["KodiReader"] = new_reader_mod.KodiReader

        self._addon = new_addon
        self._settings = new_settings
        _configure_logging(self._settings.debug_logging)
        self._version = self._read_current_version()
        self._consecutive_poll_errors = 0

        self._sounds = new_sounds_mod.SoundPlayer(
            self._addon_path, enabled=self._settings.play_sounds
        )
        self._ducker = new_ducker_mod.AudioDucker(
            enabled=self._settings.subtitle_duck_volume,
            preset=self._settings.audio_ducking_preset,
            speech_rate=self._settings.speech_rate,
        )
        self._speech = new_manager_mod.SpeechManager(
            mode=self._settings.backend,
            rate=self._settings.speech_rate,
            punctuation=self._settings.punctuation,
            on_speech=self._ducker.notify_speech,
            on_stop=self._ducker.release_now,
        )
        self._reader = new_reader_mod.KodiReader(
            provider=_XbmcStateProvider(),
            speak=self._speech.speak,
            settings=self._settings,
        )
        self._subtitles = new_subtitles_mod.SmartSubtitleReader(
            speak=self._speech.speak,
            enabled=self._settings.subtitle_reader,
            duck_volume=self._settings.subtitle_duck_volume,
            use_external_ducker=True,
        )
        self._audio_desc = new_ad_mod.AudioDescriptionPreferer(
            speak=self._speech.speak,
            enabled=self._settings.auto_audio_description,
        )
        self._focus_watcher = new_focus_mod.WindowFocusWatcher(
            enabled=self._settings.pause_when_unfocused,
        )
        self._sync_keymap()
        self._schedule_next_update()
        self._sounds.play("on")
        if new_version:
            self._speech.speak(
                f"Updated to version {new_version}",
                interrupt=False,
                important=True,
            )
        else:
            self._speech.speak(
                "Screen reader on",
                interrupt=True,
            )

    def _set_bool_setting(self, key: str, value: bool) -> None:
        try:
            self._addon.setSetting(key, "true" if value else "false")
        except Exception:
            pass
        setattr(self._settings, key, value)

    def _on_toggle_hide_dead(self, enabled: bool) -> None:
        self._set_bool_setting("hide_dead_channels", enabled)

    def _on_toggle_subtitle_reader(self, enabled: bool) -> None:
        self._set_bool_setting("subtitle_reader", enabled)
        self._subtitles.set_enabled(enabled)

    def _on_toggle_subtitle_duck(self, enabled: bool) -> None:
        self._set_bool_setting("subtitle_duck_volume", enabled)
        self._subtitles.duck_volume = enabled
        self._ducker.configure(
            enabled=enabled,
            preset=self._settings.audio_ducking_preset,
            speech_rate=self._settings.speech_rate,
        )

    def _on_toggle_brief_mode(self) -> None:
        new_val = not self._settings.brief_mode
        self._set_bool_setting("brief_mode", new_val)
        self._reader.update_settings(self._settings)
        self._speech.speak("Brief mode" if new_val else "Verbose mode", interrupt=True)

    def _run_setup_wizard(self) -> None:
        import xbmcgui  # type: ignore[import-not-found]

        dialog = xbmcgui.Dialog()
        # Step 1: Speech engine
        backend_ids = ["auto", "orca", "speechd", "espeak-ng"]
        backend_labels = [
            "Auto (Linda / Orca, then fallbacks)",
            "Linda / Orca (D-Bus)",
            "Speech Dispatcher",
            "eSpeak-NG",
        ]
        bidx = dialog.select("Setup Step 1 of 3: Choose speech engine", backend_labels)
        if bidx >= 0:
            try:
                self._addon.setSetting("backend", backend_ids[bidx])
            except Exception:
                pass
            self._settings.backend = backend_ids[bidx]
            self._speech.configure(
                self._settings.backend,
                self._settings.speech_rate,
                punctuation=self._settings.punctuation,
            )

        # Step 2: Audio ducking preset
        preset_ids = ["balanced", "subtle", "deep", "off"]
        preset_labels = [
            "VoiceOver Balanced (45% volume)",
            "Subtle (70% volume)",
            "Deep (22% volume)",
            "Off",
        ]
        pidx = dialog.select("Setup Step 2 of 3: Smooth audio ducking", preset_labels)
        if pidx >= 0:
            self._on_set_ducking_preset(preset_ids[pidx])

        # Step 3: Audio Description preference
        ad_on = dialog.yesno(
            "Setup Step 3 of 3: Audio Description",
            "Automatically switch to Audio Description (AD) audio tracks when a movie or show has one?",
            nolabel="No",
            yeslabel="Yes",
        )
        self._set_bool_setting("auto_audio_description", bool(ad_on))
        self._audio_desc.enabled = bool(ad_on)
        self._set_bool_setting("first_run_completed", True)
        self._speech.speak("Setup complete", interrupt=True)

    def _on_set_ducking_preset(self, preset: str) -> None:
        try:
            self._addon.setSetting("audio_ducking_preset", preset)
        except Exception:
            pass
        self._settings.audio_ducking_preset = preset
        enabled = preset != "off"
        self._set_bool_setting("subtitle_duck_volume", enabled)
        self._ducker.configure(
            enabled=enabled,
            preset=preset,
            speech_rate=self._settings.speech_rate,
        )

    def _set_sleep_timer(self, minutes: int) -> None:
        with self._update_lock:
            if minutes <= 0:
                self._sleep_deadline = None
                self._sleep_warned = False
            else:
                self._sleep_deadline = time.monotonic() + minutes * 60.0
                self._sleep_warned = False

    def _sleep_remaining_minutes(self) -> int:
        with self._update_lock:
            if self._sleep_deadline is None:
                return 0
            rem = self._sleep_deadline - time.monotonic()
        return max(0, int((rem + 59) // 60))

    def _check_sleep_timer(self) -> None:
        with self._update_lock:
            deadline = self._sleep_deadline
            warned = self._sleep_warned
        if deadline is None:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            with self._update_lock:
                self._sleep_deadline = None
                self._sleep_warned = False
            xbmc.executebuiltin("PlayerControl(Stop)")
            self._sounds.play("off")
            self._speech.speak("Sleep timer ended. Playback stopped.", interrupt=True)
        elif remaining <= 60 and not warned:
            with self._update_lock:
                self._sleep_warned = True
            self._speech.speak(
                "Sleep timer: one minute remaining", interrupt=False, important=True
            )

    def _check_epg_reminders(self) -> None:
        due = pop_due_reminders(self._reminders_path)
        for rem in due:
            mins = max(0, int((rem.start_ts - time.time() + 59) // 60))
            when_str = f"in {mins} minutes" if mins > 1 else "now"
            msg = f"Reminder: {rem.title} on {rem.channel_name} starts {when_str}."
            self._sounds.play("update")
            self._speech.speak(msg, interrupt=False, important=True)

            def _prompt(r=rem, m=msg) -> None:
                import xbmcgui  # type: ignore[import-not-found]

                if xbmcgui.Dialog().yesno(
                    "Live TV Reminder",
                    f"{m}\nSwitch to {r.channel_name} now?",
                    nolabel="Dismiss",
                    yeslabel="Switch now",
                ):
                    play_channel(
                        ChannelEntry(label=r.channel_name, channel_id=r.channel_id),
                        state_path=self._channels_state_path,
                    )

            self._run_dialog_async(_prompt)

    def _run_dialog_async(self, fn) -> None:
        with self._update_lock:
            if self._dialog_open:
                return
            self._dialog_open = True

        def _worker() -> None:
            try:
                fn()
            except Exception as exc:
                self._logger.exception("Interactive menu error: %s", exc)
                self._sounds.play("error")
            finally:
                with self._update_lock:
                    self._dialog_open = False

        threading.Thread(target=_worker, name="kodi-access-ui", daemon=True).start()

    def _display_backend_name(self) -> str:
        raw = self._speech.active_backend_name or self._settings.backend
        if raw == "orca":
            return "Linda"
        return raw

    def _announce_status(self) -> None:
        backend = self._display_backend_name()
        sounds_state = "on" if self._settings.play_sounds else "off"
        upd_state = "on" if self._settings.auto_update else "off"
        sub_state = "on" if self._settings.subtitle_reader else "off"
        msg = (
            f"Version {self._version}, "
            f"backend {backend}, "
            f"poll {self._settings.poll_interval_ms} milliseconds, "
            f"sounds {sounds_state}, "
            f"subtitle reader {sub_state}, "
            f"auto update {upd_state}"
        )
        self._speech.speak(msg, interrupt=True)

    def onSettingsChanged(self) -> None:  # noqa: N802
        self._settings = load_settings(self._addon)
        _configure_logging(self._settings.debug_logging)
        self._sounds.enabled = self._settings.play_sounds
        self._speech.configure(
            self._settings.backend,
            self._settings.speech_rate,
            punctuation=self._settings.punctuation,
        )
        self._reader.update_settings(self._settings)
        self._subtitles.set_enabled(self._settings.subtitle_reader)
        self._subtitles.duck_volume = self._settings.subtitle_duck_volume
        self._audio_desc.enabled = self._settings.auto_audio_description
        self._focus_watcher.enabled = self._settings.pause_when_unfocused
        self._ducker.configure(
            enabled=self._settings.subtitle_duck_volume,
            preset=self._settings.audio_ducking_preset,
            speech_rate=self._settings.speech_rate,
        )
        self._sync_keymap()
        self._schedule_next_update()

    def _dispatch_command(self, cmd: str) -> None:
        if cmd == "TOGGLE_ON_OFF":
            self._settings.enabled = not self._settings.enabled
            try:
                self._addon.setSetting("enabled", "true" if self._settings.enabled else "false")
            except Exception:
                pass
            if self._settings.enabled:
                self._reader.reset()
                self._sounds.play("on")
                self._speech.speak("Screen reader on", interrupt=True)
            else:
                self._sounds.play("off")
                self._speech.speak("Screen reader off", interrupt=True)
        elif cmd == "REPEAT":
            if not self._speech.repeat_last():
                self._speech.speak("Nothing to repeat", interrupt=True)
        elif cmd == "EXTRA":
            self._reader.announce_extra_info()
        elif cmd == "WHERE":
            self._reader.announce_current_window()
        elif cmd == "PATH":
            self._reader.announce_path()
        elif cmd in ("TIME", "DATETIME"):
            self._reader.announce_datetime()
        elif cmd == "BACKEND":
            backend = self._display_backend_name()
            self._speech.speak(f"Speech backend {backend}", interrupt=True)
        elif cmd == "RATE_UP":
            new_rate = min(100, self._settings.speech_rate + 10)
            self._settings.speech_rate = new_rate
            try:
                self._addon.setSetting("speech_rate", str(new_rate))
            except Exception:
                pass
            self._speech.configure(self._settings.backend, new_rate)
            self._speech.speak(f"Rate {new_rate}", interrupt=True)
        elif cmd == "RATE_DOWN":
            new_rate = max(-100, self._settings.speech_rate - 10)
            self._settings.speech_rate = new_rate
            try:
                self._addon.setSetting("speech_rate", str(new_rate))
            except Exception:
                pass
            self._speech.configure(self._settings.backend, new_rate)
            self._speech.speak(f"Rate {new_rate}", interrupt=True)
        elif cmd == "STATUS":
            self._announce_status()
        elif cmd == "PLAYBACK":
            self._reader.announce_playback_status()
        elif cmd == "STOP":
            self._speech.stop()
        elif cmd == "CHECK_UPDATE":
            self._start_update_check(manual=True)
        elif cmd == "RELOAD":
            with self._update_lock:
                self._manual_reload_requested = True
        elif cmd == "TOGGLE_BRIEF":
            self._on_toggle_brief_mode()
        elif cmd == "ACCESS_HUB":
            settings_summary = {
                "backend": self._settings.backend,
                "speech_rate": self._settings.speech_rate,
                "audio_ducking_preset": self._settings.audio_ducking_preset,
                "brief_mode": self._settings.brief_mode,
                "pause_when_unfocused": self._settings.pause_when_unfocused,
                "auto_audio_description": self._settings.auto_audio_description,
                "subtitle_reader": self._settings.subtitle_reader,
                "hide_dead_channels": self._settings.hide_dead_channels,
                "poll_interval_ms": self._settings.poll_interval_ms,
            }
            self._run_dialog_async(
                lambda: open_access_hub(
                    profile_dir=self._profile_dir,
                    state_path=self._channels_state_path,
                    reminders_path=self._reminders_path,
                    health_cache_path=self._health_cache_path,
                    iptv_data_dir=self._iptv_data_dir,
                    addon=self._addon,
                    version=self._version,
                    hide_dead_channels=self._settings.hide_dead_channels,
                    subtitle_reader_enabled=self._settings.subtitle_reader,
                    subtitle_duck_enabled=self._settings.subtitle_duck_volume,
                    subtitle_status=self._subtitles.status,
                    ducking_preset=self._settings.audio_ducking_preset,
                    brief_mode=self._settings.brief_mode,
                    kodi_log_path=self._kodi_log_path,
                    active_backend=self._display_backend_name(),
                    settings_summary=settings_summary,
                    on_toggle_hide_dead=self._on_toggle_hide_dead,
                    on_toggle_subtitle_reader=self._on_toggle_subtitle_reader,
                    on_toggle_subtitle_duck=self._on_toggle_subtitle_duck,
                    on_set_ducking_preset=self._on_set_ducking_preset,
                    on_toggle_brief_mode=self._on_toggle_brief_mode,
                    on_run_wizard=self._run_setup_wizard,
                    on_backup_restored=self.onSettingsChanged,
                    speak=self._speech.speak,
                    set_sleep_timer=self._set_sleep_timer,
                    sleep_remaining_minutes=self._sleep_remaining_minutes,
                    on_command=self._dispatch_command,
                )
            )
        elif cmd == "MEDIA_PLAYER":
            self._run_dialog_async(
                lambda: open_accessible_player(
                    speak=self._speech.speak,
                    subtitle_reader_enabled=self._settings.subtitle_reader,
                    subtitle_duck_enabled=self._settings.subtitle_duck_volume,
                    ducking_preset=self._settings.audio_ducking_preset,
                    on_toggle_subtitle_reader=self._on_toggle_subtitle_reader,
                    on_toggle_subtitle_duck=self._on_toggle_subtitle_duck,
                    on_set_ducking_preset=self._on_set_ducking_preset,
                    subtitle_status=self._subtitles.status,
                )
            )
        elif cmd == "CHANNEL_SEARCH":
            self._run_dialog_async(
                lambda: open_channel_search(
                    state_path=self._channels_state_path,
                    iptv_data_dir=self._iptv_data_dir,
                    reminders_path=self._reminders_path,
                    health_cache_path=self._health_cache_path,
                    hide_dead=self._settings.hide_dead_channels,
                    speak=self._speech.speak,
                )
            )
        elif cmd == "ADDON_MANAGER":
            self._run_dialog_async(lambda: open_addon_manager(speak=self._speech.speak))
        elif cmd == "HELP":
            self._speech.speak(HELP_TEXT, interrupt=True)
        elif cmd == "SETTINGS":
            xbmc.executebuiltin(f"Addon.OpenSettings({ADDON_ID})")

    def onNotification(self, sender: str, method: str, data: str) -> None:  # noqa: N802
        if sender != ADDON_ID:
            return
        cmd = method.split(".")[-1].upper()
        if self._logger.isEnabledFor(logging.DEBUG):
            self._logger.debug("Command received: %s", cmd)
        self._dispatch_command(cmd)

    def run(self) -> None:
        self._logger.info(
            "Starting Kodi Access v%s (enabled=%s, backend=%s, poll=%sms)",
            self._version,
            self._settings.enabled,
            self._settings.backend,
            self._settings.poll_interval_ms,
        )
        if self._settings.enabled:
            self._sounds.play("on")
            if self._settings.announce_startup:
                self._speech.speak("Screen reader on", interrupt=False)

        while not self.abortRequested():
            pending_ver = None
            manual_reload = False
            with self._update_lock:
                if self._pending_reload_version is not None:
                    pending_ver = self._pending_reload_version
                    self._pending_reload_version = None
                if self._manual_reload_requested:
                    self._manual_reload_requested = False
                    manual_reload = True

            if pending_ver is not None or manual_reload:
                try:
                    self._hot_reload_reader(pending_ver)
                except Exception as exc:
                    self._logger.exception("Hot-reload failed: %s", exc)
                    self._sounds.play("error")

            now = time.monotonic()
            if self._settings.auto_update and now >= self._next_update_check:
                is_startup = self._startup_check_pending
                self._startup_check_pending = False
                self._start_update_check(manual=False, force=is_startup)

            self._check_sleep_timer()

            if now >= self._next_reminder_check:
                self._next_reminder_check = now + _REMINDER_CHECK_INTERVAL_SEC
                try:
                    self._check_epg_reminders()
                except Exception as exc:
                    self._logger.debug("Reminder check failed: %s", exc)

            if self._settings.subtitle_reader and now >= self._next_subtitle_tick:
                self._next_subtitle_tick = now + _SUBTITLE_POLL_INTERVAL_SEC
                try:
                    self._subtitles.tick()
                except Exception as exc:
                    self._logger.debug("Subtitle tick failed: %s", exc)

            if self._settings.auto_audio_description and now >= self._next_ad_check:
                self._next_ad_check = now + 2.0
                try:
                    if xbmc.getCondVisibility("Player.HasVideo"):
                        self._audio_desc.check_and_select()
                    else:
                        self._audio_desc.reset()
                except Exception as exc:
                    self._logger.debug("Audio description check failed: %s", exc)

            # Smart Focus Sync: skip UI polling while user Alt+Tabbed to another app
            if not self._focus_watcher.is_kodi_focused():
                if self.waitForAbort(0.25):
                    break
                continue

            try:
                self._reader.poll()
                self._consecutive_poll_errors = 0
            except Exception as exc:
                self._consecutive_poll_errors += 1
                if self._consecutive_poll_errors <= 2 or self._consecutive_poll_errors % 20 == 0:
                    self._logger.exception("Poll error (%s): %s", self._consecutive_poll_errors, exc)
                if self._consecutive_poll_errors == _MAX_CONSECUTIVE_POLL_ERRORS:
                    self._sounds.play("error")

            delay_sec = max(0.015, self._settings.poll_interval_ms / 1000.0)
            if self.waitForAbort(delay_sec):
                break

        self._logger.info("Stopping Kodi Access")
        self._subtitles.close()
        self._sounds.play("off")
        self._speech.close()
        self._ducker.close()


def main() -> None:
    service = KodiOrcaService()
    service.run()


if __name__ == "__main__":
    main()
