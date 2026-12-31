"""Full Linda / Orca D-Bus speech backend (supports both Orca and Orca1 interfaces).

Matches ``getlinda/linda`` ``source/linuxPlatform/speakService.py`` directly:
- Legacy / standard: ``org.gnome.Orca.Service`` + ``PresentMessage(s)`` and
  ``/org/gnome/Orca/Service/SpeechAndVerbosityManager`` ``ExecuteCommand("InterruptSpeech", false)``
- Orca 51+ / Linda secondary: ``org.gnome.Orca1.Service`` + ``SpeakMessage(s)`` /
  ``PresentMessage(s)`` and ``/org/gnome/Orca1/Service/SpeechManager`` ``InterruptSpeech(false)``

Uses persistent ``Gio.DBusProxy`` objects with local ``get_name_owner()`` checks
(~0.015 ms) and ``NO_AUTO_START`` calls (~0.2 ms round-trip). Falls back to the
``gdbus`` CLI if PyGObject is unavailable inside Kodi's Python runtime.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
from typing import Any

from .base import SpeechBackend

LOGGER = logging.getLogger("kodi_orca.backend.orca")

ORCA_BUS_NAME = "org.gnome.Orca.Service"
ORCA_OBJ_PATH = "/org/gnome/Orca/Service"
ORCA_IFACE = "org.gnome.Orca.Service"
ORCA_SPEECH_MGR_PATH = "/org/gnome/Orca/Service/SpeechAndVerbosityManager"
ORCA_MODULE_IFACE = "org.gnome.Orca.Module"

ORCA1_BUS_NAME = "org.gnome.Orca1.Service"
ORCA1_OBJ_PATH = "/org/gnome/Orca1/Service"
ORCA1_IFACE = "org.gnome.Orca1.Service"
ORCA1_SPEECH_MGR_PATH = "/org/gnome/Orca1/Service/SpeechManager"
ORCA1_SPEECH_IFACE = "org.gnome.Orca1.SpeechManager"

# Matches Linda's MAX_MESSAGE_LENGTH in speakService.py
MAX_MESSAGE_LENGTH = 10_000


class OrcaBackend(SpeechBackend):
    """Send announcements directly to Linda / Orca via session D-Bus."""

    name = "orca"

    def __init__(self, *, timeout_ms: int = 350, availability_ttl: float = 2.0) -> None:
        self._timeout_ms = timeout_ms
        self._availability_ttl = availability_ttl
        self._lock = threading.Lock()
        self._use_gi = False
        self._call_flags = 0

        self._orca_proxy: Any = None
        self._orca_speech_proxy: Any = None
        self._orca1_proxy: Any = None
        self._orca1_speech_proxy: Any = None

        self._gdbus_path: str | None = shutil.which("gdbus")
        self._last_gdbus_check = 0.0
        self._last_gdbus_target: str | None = None
        self._init_gi()

    def _init_gi(self) -> None:
        try:
            from gi.repository import Gio, GLib  # noqa: F401
        except Exception as exc:
            LOGGER.info("PyGObject unavailable (%s); will use gdbus fallback", exc)
            self._use_gi = False
            return

        try:
            proxy_flags = (
                Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES
                | Gio.DBusProxyFlags.DO_NOT_AUTO_START
            )
            self._call_flags = Gio.DBusCallFlags.NO_AUTO_START
            self._orca_proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION,
                proxy_flags,
                None,
                ORCA_BUS_NAME,
                ORCA_OBJ_PATH,
                ORCA_IFACE,
                None,
            )
            self._orca_speech_proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION,
                proxy_flags,
                None,
                ORCA_BUS_NAME,
                ORCA_SPEECH_MGR_PATH,
                ORCA_MODULE_IFACE,
                None,
            )
            self._orca1_proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION,
                proxy_flags,
                None,
                ORCA1_BUS_NAME,
                ORCA1_OBJ_PATH,
                ORCA1_IFACE,
                None,
            )
            self._orca1_speech_proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION,
                proxy_flags,
                None,
                ORCA1_BUS_NAME,
                ORCA1_SPEECH_MGR_PATH,
                ORCA1_SPEECH_IFACE,
                None,
            )
            self._use_gi = True
        except Exception as exc:
            LOGGER.warning("Failed to create Gio D-Bus proxies (%s); using gdbus", exc)
            self._use_gi = False
            self._orca_proxy = None
            self._orca_speech_proxy = None
            self._orca1_proxy = None
            self._orca1_speech_proxy = None

    def _active_gi_target(self) -> str | None:
        if not self._use_gi:
            return None
        try:
            if self._orca_proxy is not None and self._orca_proxy.get_name_owner():
                return "orca"
        except Exception:
            pass
        try:
            if self._orca1_proxy is not None and self._orca1_proxy.get_name_owner():
                return "orca1"
        except Exception:
            pass
        return None

    def _gdbus_name_has_owner(self, bus_name: str) -> bool:
        if not self._gdbus_path:
            return False
        try:
            proc = subprocess.run(
                [
                    self._gdbus_path,
                    "call",
                    "--session",
                    "--dest",
                    "org.freedesktop.DBus",
                    "--object-path",
                    "/org/freedesktop/DBus",
                    "--method",
                    "org.freedesktop.DBus.NameHasOwner",
                    bus_name,
                ],
                capture_output=True,
                text=True,
                timeout=max(0.4, self._timeout_ms / 1000.0),
                check=False,
            )
            return proc.returncode == 0 and "true" in proc.stdout.lower()
        except Exception:
            return False

    def _active_gdbus_target(self) -> str | None:
        if not self._gdbus_path:
            return None
        now = time.monotonic()
        if now - self._last_gdbus_check < self._availability_ttl:
            return self._last_gdbus_target
        target: str | None = None
        if self._gdbus_name_has_owner(ORCA_BUS_NAME):
            target = "orca"
        elif self._gdbus_name_has_owner(ORCA1_BUS_NAME):
            target = "orca1"
        self._last_gdbus_check = now
        self._last_gdbus_target = target
        return target

    def is_available(self) -> bool:
        with self._lock:
            if self._use_gi:
                return self._active_gi_target() is not None
            return self._active_gdbus_target() is not None

    def _stop_gi(self, target: str) -> bool:
        try:
            from gi.repository import GLib

            if target == "orca" and self._orca_speech_proxy is not None:
                self._orca_speech_proxy.call_sync(
                    "ExecuteCommand",
                    GLib.Variant("(sb)", ("InterruptSpeech", False)),
                    self._call_flags,
                    self._timeout_ms,
                    None,
                )
                return True
            if target == "orca1" and self._orca1_speech_proxy is not None:
                self._orca1_speech_proxy.call_sync(
                    "InterruptSpeech",
                    GLib.Variant("(b)", (False,)),
                    self._call_flags,
                    self._timeout_ms,
                    None,
                )
                return True
        except Exception as exc:
            LOGGER.debug("Gio interrupt (%s) failed: %s", target, exc)
        return False

    def _stop_gdbus(self, target: str) -> None:
        if not self._gdbus_path:
            return
        if target == "orca1":
            cmd = [
                self._gdbus_path,
                "call",
                "--session",
                "--dest",
                ORCA1_BUS_NAME,
                "--object-path",
                ORCA1_SPEECH_MGR_PATH,
                "--method",
                f"{ORCA1_SPEECH_IFACE}.InterruptSpeech",
                "false",
            ]
        else:
            cmd = [
                self._gdbus_path,
                "call",
                "--session",
                "--dest",
                ORCA_BUS_NAME,
                "--object-path",
                ORCA_SPEECH_MGR_PATH,
                "--method",
                f"{ORCA_MODULE_IFACE}.ExecuteCommand",
                "InterruptSpeech",
                "false",
            ]
        try:
            subprocess.run(
                cmd,
                capture_output=True,
                timeout=max(0.4, self._timeout_ms / 1000.0),
                check=False,
            )
        except Exception as exc:
            LOGGER.debug("gdbus interrupt (%s) failed: %s", target, exc)

    def stop(self) -> None:
        with self._lock:
            if self._use_gi:
                target = self._active_gi_target()
                if target:
                    self._stop_gi(target)
                return
            target = self._active_gdbus_target()
            if target:
                self._stop_gdbus(target)

    def _speak_gi(self, target: str, text: str, interrupt: bool) -> bool:
        try:
            from gi.repository import GLib

            if interrupt:
                self._stop_gi(target)

            if target == "orca" and self._orca_proxy is not None:
                res = self._orca_proxy.call_sync(
                    "PresentMessage",
                    GLib.Variant("(s)", (text,)),
                    self._call_flags,
                    self._timeout_ms,
                    None,
                )
                return bool(res.unpack()[0])

            if target == "orca1" and self._orca1_proxy is not None:
                res = self._orca1_proxy.call_sync(
                    "SpeakMessage",
                    GLib.Variant("(s)", (text,)),
                    self._call_flags,
                    self._timeout_ms,
                    None,
                )
                return bool(res.unpack()[0])
        except Exception as exc:
            LOGGER.debug("Gio speak (%s) failed: %s", target, exc)
        return False

    def _speak_gdbus(self, target: str, text: str, interrupt: bool) -> bool:
        if not self._gdbus_path:
            return False
        if interrupt:
            self._stop_gdbus(target)
        if target == "orca1":
            dest, path, method = ORCA1_BUS_NAME, ORCA1_OBJ_PATH, f"{ORCA1_IFACE}.SpeakMessage"
        else:
            dest, path, method = ORCA_BUS_NAME, ORCA_OBJ_PATH, f"{ORCA_IFACE}.PresentMessage"
        try:
            proc = subprocess.run(
                [
                    self._gdbus_path,
                    "call",
                    "--session",
                    "--dest",
                    dest,
                    "--object-path",
                    path,
                    "--method",
                    method,
                    "--",
                    text,
                ],
                capture_output=True,
                text=True,
                timeout=max(0.6, self._timeout_ms / 1000.0),
                check=False,
            )
            ok = proc.returncode == 0
            if ok:
                self._last_gdbus_check = time.monotonic()
                self._last_gdbus_target = target
            else:
                self._last_gdbus_check = 0.0
                self._last_gdbus_target = None
            return ok
        except Exception as exc:
            LOGGER.debug("gdbus speak (%s) failed: %s", target, exc)
            self._last_gdbus_check = 0.0
            self._last_gdbus_target = None
            return False

    def speak(self, text: str, interrupt: bool = True) -> bool:
        cleaned = text.strip()
        if not cleaned:
            return True
        if len(cleaned) > MAX_MESSAGE_LENGTH:
            cleaned = cleaned[:MAX_MESSAGE_LENGTH]
        with self._lock:
            if self._use_gi:
                target = self._active_gi_target()
                if not target:
                    return False
                if self._speak_gi(target, cleaned, interrupt):
                    return True
                # Fallback to Orca1 if primary failed mid-handover
                alt = "orca1" if target == "orca" else "orca"
                return self._speak_gi(alt, cleaned, interrupt)
            target = self._active_gdbus_target()
            if not target:
                return False
            return self._speak_gdbus(target, cleaned, interrupt)

    def close(self) -> None:
        with self._lock:
            self._orca_proxy = None
            self._orca_speech_proxy = None
            self._orca1_proxy = None
            self._orca1_speech_proxy = None
            self._last_gdbus_check = 0.0
            self._last_gdbus_target = None
