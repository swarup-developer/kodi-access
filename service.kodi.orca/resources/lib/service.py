"""Kodi service entrypoint with CC0 earcon sounds and in-process hot-reload updater."""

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
from backends.manager import SpeechManager
from keymap_manager import install_keymap, remove_keymap
from reader import KodiReader
from settings import load_settings
from sounds import SoundPlayer
from updater import (
    download_and_install_update,
    fetch_latest_release,
    format_whats_new,
    should_check_now,
)

ADDON_ID = "service.kodi.orca"
HELP_TEXT = (
    "Kodi Orca Reader shortcuts. "
    "F12 toggles speech. "
    "Shift F12 repeats last message. "
    "Alt F12 reads item details. "
    "Control F12 opens settings. "
    "Control Shift W reads window and position. "
    "Control Shift P reads current folder path. "
    "Control Shift T reads playback status. "
    "Control Shift D or C reads time and date. "
    "Control Shift B reads active speech backend. "
    "Control Shift I reads reader status. "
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

        self._settings = load_settings(self._addon)
        _configure_logging(self._settings.debug_logging)
        self._logger = logging.getLogger("kodi_orca.service")

        self._version = self._read_current_version()
        self._sounds = SoundPlayer(self._addon_path, enabled=self._settings.play_sounds)
        self._speech = SpeechManager(
            mode=self._settings.backend,
            rate=self._settings.speech_rate,
            punctuation=self._settings.punctuation,
        )
        self._reader = KodiReader(
            provider=_XbmcStateProvider(),
            speak=self._speech.speak,
            settings=self._settings,
        )
        self._sync_keymap()

        self._update_lock = threading.Lock()
        self._checking_update = False
        self._pending_reload_version: str | None = None
        self._manual_reload_requested = False
        self._consecutive_poll_errors = 0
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

            self._logger.info("Update found: %s (current %s)", info.version, self._version)
            self._sounds.play("update")
            whats_new = format_whats_new(info.notes)
            if whats_new:
                announce = (
                    f"Update found, version {info.version}. "
                    f"What's new: {whats_new}. Installing."
                )
            else:
                announce = f"Update found, version {info.version}. Installing."
            self._speech.speak(announce, interrupt=False, important=True)

            new_version = download_and_install_update(
                info,
                self._addon_path,
                current_version=self._version,
            )
            with self._update_lock:
                self._pending_reload_version = new_version
        except Exception as exc:
            self._logger.warning("Auto-update failed: %s", exc)
            self._sounds.play("error")
            if manual:
                self._speech.speak("Update failed", interrupt=True)
        finally:
            with self._update_lock:
                self._checking_update = False

    def _hot_reload_reader(self, new_version: str | None = None) -> None:
        """Restart the screen reader in-process without restarting Kodi.

        Imports and validates all updated modules BEFORE tearing down the
        currently running speech manager, so a failed import keeps speech alive.
        """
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
            new_manager_mod = importlib.import_module("backends.manager")
            new_reader_mod = importlib.import_module("reader")
            new_addon = xbmcaddon.Addon(ADDON_ID)
            new_settings = new_settings_mod.load_settings(new_addon)
        except Exception:
            # Restore previous working modules so the running reader stays intact
            for mod_name in _RELOADABLE_MODULES:
                sys.modules.pop(mod_name, None)
            sys.modules.update(backup_modules)
            raise

        self._sounds.play("off")
        self._speech.stop()
        self._speech.close()

        # Refresh all module-level references so subsequent updates use new code
        globals()["load_settings"] = new_settings_mod.load_settings
        globals()["install_keymap"] = new_keymap_mod.install_keymap
        globals()["remove_keymap"] = new_keymap_mod.remove_keymap
        globals()["SoundPlayer"] = new_sounds_mod.SoundPlayer
        globals()["fetch_latest_release"] = new_updater_mod.fetch_latest_release
        globals()["download_and_install_update"] = new_updater_mod.download_and_install_update
        globals()["format_whats_new"] = new_updater_mod.format_whats_new
        globals()["should_check_now"] = new_updater_mod.should_check_now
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
        self._speech = new_manager_mod.SpeechManager(
            mode=self._settings.backend,
            rate=self._settings.speech_rate,
            punctuation=self._settings.punctuation,
        )
        self._reader = new_reader_mod.KodiReader(
            provider=_XbmcStateProvider(),
            speak=self._speech.speak,
            settings=self._settings,
        )
        self._sync_keymap()
        self._schedule_next_update()
        self._sounds.play("on")
        if new_version:
            self._speech.speak(
                f"Screen reader updated to version {new_version}",
                interrupt=False,
                important=True,
            )
        else:
            self._speech.speak(
                f"Screen reader restarted, version {self._version}",
                interrupt=True,
            )

    def _announce_status(self) -> None:
        backend = self._speech.active_backend_name or self._settings.backend
        sounds_state = "on" if self._settings.play_sounds else "off"
        upd_state = "on" if self._settings.auto_update else "off"
        msg = (
            f"Kodi Orca Reader version {self._version}, "
            f"backend {backend}, "
            f"poll {self._settings.poll_interval_ms} milliseconds, "
            f"sounds {sounds_state}, "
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
        self._sync_keymap()
        self._schedule_next_update()
        self._logger.info(
            "Settings reloaded (enabled=%s, backend=%s, poll=%sms, sounds=%s, auto_update=%s)",
            self._settings.enabled,
            self._settings.backend,
            self._settings.poll_interval_ms,
            self._settings.play_sounds,
            self._settings.auto_update,
        )

    def onNotification(self, sender: str, method: str, data: str) -> None:  # noqa: N802
        if sender != ADDON_ID:
            return
        cmd = method.split(".")[-1].upper()
        if self._logger.isEnabledFor(logging.DEBUG):
            self._logger.debug("Command received: %s", cmd)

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
            backend = self._speech.active_backend_name or self._settings.backend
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
        elif cmd == "HELP":
            self._speech.speak(HELP_TEXT, interrupt=True)
        elif cmd == "SETTINGS":
            xbmc.executebuiltin(f"Addon.OpenSettings({ADDON_ID})")

    def run(self) -> None:
        self._logger.info(
            "Starting Kodi Orca Screen Reader v%s (enabled=%s, backend=%s, poll=%sms)",
            self._version,
            self._settings.enabled,
            self._settings.backend,
            self._settings.poll_interval_ms,
        )
        if self._settings.enabled:
            self._sounds.play("on")
            if self._settings.announce_startup:
                self._speech.speak("Kodi Orca Reader ready", interrupt=False)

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

            if self._settings.auto_update and time.monotonic() >= self._next_update_check:
                is_startup = self._startup_check_pending
                self._startup_check_pending = False
                self._start_update_check(manual=False, force=is_startup)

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

        self._logger.info("Stopping Kodi Orca Screen Reader")
        self._sounds.play("off")
        self._speech.close()


def main() -> None:
    service = KodiOrcaService()
    service.run()


if __name__ == "__main__":
    main()
