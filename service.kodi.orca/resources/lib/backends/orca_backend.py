"""Orca / Linda D-Bus speech backend (org.gnome.Orca.Service).

Prefers PyGObject (``gi.repository.Gio``) for sub-millisecond in-process D-Bus
calls and automatically falls back to the ``gdbus`` CLI if PyGObject is not
importable inside Kodi's Python runtime.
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


class OrcaBackend(SpeechBackend):
    """Send announcements directly to Orca / Linda via D-Bus."""

    name = "orca"

    def __init__(self, *, timeout_ms: int = 800, availability_ttl: float = 2.0) -> None:
        self._timeout_ms = timeout_ms
        self._availability_ttl = availability_ttl
        self._lock = threading.Lock()
        self._use_gi: bool | None = None
        self._dbus_proxy: Any = None
        self._speech_mgr_proxy: Any = None
        self._bus_proxy: Any = None
        self._gdbus_path: str | None = shutil.which("gdbus")
        self._last_avail_check = 0.0
        self._last_avail_result = False
        self._init_gi()

    def _init_gi(self) -> None:
        try:
            from gi.repository import Gio, GLib  # noqa: F401
        except Exception as exc:
            LOGGER.info("PyGObject unavailable (%s); will use gdbus fallback", exc)
            self._use_gi = False
            return

        try:
            flags = (
                Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES
                | Gio.DBusProxyFlags.DO_NOT_AUTO_START
            )
            self._bus_proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION,
                Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES,
                None,
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                None,
            )
            self._dbus_proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION,
                flags,
                None,
                ORCA_BUS_NAME,
                ORCA_OBJ_PATH,
                ORCA_IFACE,
                None,
            )
            self._speech_mgr_proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION,
                flags,
                None,
                ORCA_BUS_NAME,
                ORCA_SPEECH_MGR_PATH,
                ORCA_MODULE_IFACE,
                None,
            )
            self._use_gi = True
        except Exception as exc:
            LOGGER.warning("Failed to create Gio D-Bus proxies (%s); using gdbus", exc)
            self._use_gi = False
            self._dbus_proxy = None
            self._speech_mgr_proxy = None
            self._bus_proxy = None

    def _name_has_owner_gi(self) -> bool:
        if self._dbus_proxy is not None:
            owner = self._dbus_proxy.get_name_owner()
            if owner:
                return True
        if self._bus_proxy is not None:
            from gi.repository import GLib

            res = self._bus_proxy.call_sync(
                "NameHasOwner",
                GLib.Variant("(s)", (ORCA_BUS_NAME,)),
                0,
                self._timeout_ms,
                None,
            )
            return bool(res.unpack()[0])
        return False

    def _name_has_owner_gdbus(self) -> bool:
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
                    ORCA_BUS_NAME,
                ],
                capture_output=True,
                text=True,
                timeout=max(0.5, self._timeout_ms / 1000.0),
                check=False,
            )
            return proc.returncode == 0 and "true" in proc.stdout.lower()
        except Exception:
            return False

    def is_available(self) -> bool:
        now = time.monotonic()
        with self._lock:
            if now - self._last_avail_check < self._availability_ttl:
                return self._last_avail_result
            available = False
            if self._use_gi:
                try:
                    available = self._name_has_owner_gi()
                except Exception:
                    available = False
            if not available and self._gdbus_path:
                available = self._name_has_owner_gdbus()
            self._last_avail_check = now
            self._last_avail_result = available
            return available

    def _invalidate_cache(self) -> None:
        self._last_avail_check = 0.0
        self._last_avail_result = False

    def _stop_gi(self) -> bool:
        if not self._use_gi or self._speech_mgr_proxy is None:
            return False
        try:
            from gi.repository import GLib

            self._speech_mgr_proxy.call_sync(
                "ExecuteCommand",
                GLib.Variant("(sb)", ("InterruptSpeech", False)),
                0,
                self._timeout_ms,
                None,
            )
            return True
        except Exception as exc:
            LOGGER.debug("Gio InterruptSpeech failed: %s", exc)
            return False

    def _stop_gdbus(self) -> None:
        if not self._gdbus_path:
            return
        try:
            subprocess.run(
                [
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
                ],
                capture_output=True,
                timeout=max(0.5, self._timeout_ms / 1000.0),
                check=False,
            )
        except Exception as exc:
            LOGGER.debug("gdbus InterruptSpeech failed: %s", exc)

    def stop(self) -> None:
        with self._lock:
            if self._use_gi and self._stop_gi():
                return
            self._stop_gdbus()

    def _speak_gi(self, text: str, interrupt: bool) -> bool:
        if not self._use_gi or self._dbus_proxy is None:
            return False
        try:
            from gi.repository import GLib

            if interrupt and self._speech_mgr_proxy is not None:
                try:
                    self._speech_mgr_proxy.call_sync(
                        "ExecuteCommand",
                        GLib.Variant("(sb)", ("InterruptSpeech", False)),
                        0,
                        self._timeout_ms,
                        None,
                    )
                except Exception:
                    pass

            result = self._dbus_proxy.call_sync(
                "PresentMessage",
                GLib.Variant("(s)", (text,)),
                0,
                self._timeout_ms,
                None,
            )
            ok = bool(result.unpack()[0])
            return ok
        except Exception as exc:
            LOGGER.debug("Gio PresentMessage failed: %s", exc)
            self._invalidate_cache()
            return False

    def _speak_gdbus(self, text: str, interrupt: bool) -> bool:
        if not self._gdbus_path:
            return False
        if interrupt:
            self._stop_gdbus()
        try:
            proc = subprocess.run(
                [
                    self._gdbus_path,
                    "call",
                    "--session",
                    "--dest",
                    ORCA_BUS_NAME,
                    "--object-path",
                    ORCA_OBJ_PATH,
                    "--method",
                    f"{ORCA_IFACE}.PresentMessage",
                    text,
                ],
                capture_output=True,
                text=True,
                timeout=max(0.8, self._timeout_ms / 1000.0),
                check=False,
            )
            if proc.returncode == 0:
                return True
            self._invalidate_cache()
            return False
        except Exception as exc:
            LOGGER.debug("gdbus PresentMessage failed: %s", exc)
            self._invalidate_cache()
            return False

    def speak(self, text: str, interrupt: bool = True) -> bool:
        cleaned = text.strip()
        if not cleaned:
            return True
        with self._lock:
            if self._use_gi and self._speak_gi(cleaned, interrupt):
                self._last_avail_check = time.monotonic()
                self._last_avail_result = True
                return True
            if self._speak_gdbus(cleaned, interrupt):
                self._last_avail_check = time.monotonic()
                self._last_avail_result = True
                return True
            return False

    def close(self) -> None:
        with self._lock:
            self._dbus_proxy = None
            self._speech_mgr_proxy = None
            self._bus_proxy = None
            self._invalidate_cache()
