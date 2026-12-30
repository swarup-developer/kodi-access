"""Kodi service entrypoint for Kodi Orca Screen Reader."""

from __future__ import annotations

import logging
import os
import sys

_LIB_DIR = os.path.dirname(os.path.abspath(__file__))
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

import xbmc  # type: ignore[import-not-found]
import xbmcaddon  # type: ignore[import-not-found]
import xbmcvfs  # type: ignore[import-not-found]

from backends.manager import SpeechManager
from keymap_manager import install_keymap, remove_keymap
from reader import KodiReader
from settings import load_settings

ADDON_ID = "service.kodi.orca"
HELP_TEXT = (
    "Kodi Orca Reader shortcuts. "
    "F12 toggles speech. "
    "Shift F12 repeats last message. "
    "Alt F12 reads item details. "
    "Control F12 opens settings. "
    "Control Shift W reads window and position. "
    "Control Shift T reads playback status. "
    "Control Shift S stops speech. "
    "Control F1 reads this help."
)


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
        self._settings = load_settings(self._addon)
        _configure_logging(self._settings.debug_logging)
        self._logger = logging.getLogger("kodi_orca.service")

        self._speech = SpeechManager(
            mode=self._settings.backend,
            rate=self._settings.speech_rate,
        )
        self._reader = KodiReader(
            provider=_XbmcStateProvider(),
            speak=self._speech.speak,
            settings=self._settings,
        )
        self._sync_keymap()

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

    def onSettingsChanged(self) -> None:  # noqa: N802
        self._settings = load_settings(self._addon)
        _configure_logging(self._settings.debug_logging)
        self._speech.configure(self._settings.backend, self._settings.speech_rate)
        self._reader.update_settings(self._settings)
        self._sync_keymap()
        self._logger.info(
            "Settings reloaded (enabled=%s, backend=%s, poll=%sms)",
            self._settings.enabled,
            self._settings.backend,
            self._settings.poll_interval_ms,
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
                self._speech.speak("Screen reader on", interrupt=True)
            else:
                self._speech.speak("Screen reader off", interrupt=True)
        elif cmd == "REPEAT":
            if not self._speech.repeat_last():
                self._speech.speak("Nothing to repeat", interrupt=True)
        elif cmd == "EXTRA":
            self._reader.announce_extra_info()
        elif cmd == "WHERE":
            self._reader.announce_current_window()
        elif cmd == "PLAYBACK":
            self._reader.announce_playback_status()
        elif cmd == "STOP":
            self._speech.stop()
        elif cmd == "HELP":
            self._speech.speak(HELP_TEXT, interrupt=True)
        elif cmd == "SETTINGS":
            xbmc.executebuiltin(f"Addon.OpenSettings({ADDON_ID})")

    def run(self) -> None:
        self._logger.info(
            "Starting Kodi Orca Screen Reader (enabled=%s, backend=%s, poll=%sms)",
            self._settings.enabled,
            self._settings.backend,
            self._settings.poll_interval_ms,
        )
        if self._settings.enabled and self._settings.announce_startup:
            self._speech.speak("Kodi Orca Reader ready", interrupt=False)

        while not self.abortRequested():
            try:
                self._reader.poll()
            except Exception as exc:
                self._logger.exception("Poll error: %s", exc)
            delay_sec = max(0.015, self._settings.poll_interval_ms / 1000.0)
            if self.waitForAbort(delay_sec):
                break

        self._logger.info("Stopping Kodi Orca Screen Reader")
        self._speech.close()


def main() -> None:
    service = KodiOrcaService()
    service.run()


if __name__ == "__main__":
    main()
