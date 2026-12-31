"""Smart Focus Sync: detect when Kodi loses desktop window focus on Linux X11.

When you Alt+Tab to another app (browser, NvGram, terminal), Kodi Access pauses
UI focus polling so it doesn't waste CPU or accidentally speak over another app,
while keeping timers, EPG reminders, and update checks alive. Resumes instantly
when Kodi regains focus.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time

_WIN_ID_RE = re.compile(r"0x[0-9a-fA-F]+")
_PID_RE = re.compile(r"=\s*(\d+)")
_WM_CLASS_KODI_RE = re.compile(r'"\s*(?:kodi|kodi\.bin)\s*"', re.IGNORECASE)


def parse_active_window_id(xprop_root_output: str) -> str | None:
    """Parse ``_NET_ACTIVE_WINDOW`` output from ``xprop`` into a hex window ID."""
    m = _WIN_ID_RE.search(xprop_root_output or "")
    if not m:
        return None
    wid = m.group(0)
    if wid.lower() in ("0x0", "0x00000000"):
        return None
    return wid


def parse_window_pid(xprop_pid_output: str) -> int | None:
    m = _PID_RE.search(xprop_pid_output or "")
    return int(m.group(1)) if m else None


class WindowFocusWatcher:
    """Lightweight cached X11 focus checker matching the active window to Kodi."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        cache_ttl_sec: float = 0.35,
        kodi_pid: int | None = None,
    ) -> None:
        self.enabled = enabled
        self._cache_ttl = max(0.1, float(cache_ttl_sec))
        self._kodi_pid = os.getpid() if kodi_pid is None else kodi_pid
        self._xprop = shutil.which("xprop")
        self._session_type = os.environ.get("XDG_SESSION_TYPE", "").lower()
        self._supported = bool(self._xprop and self._session_type != "wayland")
        self._last_check = 0.0
        self._last_focused = True

    @property
    def supported(self) -> bool:
        return self._supported

    def is_kodi_focused(self) -> bool:
        """Return True if Kodi currently owns desktop focus (or focus check is unavailable)."""
        if not self.enabled or not self._supported or not self._xprop:
            return True

        now = time.monotonic()
        if now - self._last_check < self._cache_ttl:
            return self._last_focused

        focused = self._query_x11_focus()
        self._last_check = now
        self._last_focused = focused
        return focused

    def _query_x11_focus(self) -> bool:
        if not self._xprop:
            return True
        try:
            root_proc = subprocess.run(
                [self._xprop, "-root", "_NET_ACTIVE_WINDOW"],
                capture_output=True,
                text=True,
                timeout=0.35,
                check=False,
            )
            if root_proc.returncode != 0:
                return True
            win_id = parse_active_window_id(root_proc.stdout)
            if not win_id:
                return False

            info_proc = subprocess.run(
                [self._xprop, "-id", win_id, "_NET_WM_PID", "WM_CLASS"],
                capture_output=True,
                text=True,
                timeout=0.35,
                check=False,
            )
            if info_proc.returncode != 0:
                return True

            pid = parse_window_pid(info_proc.stdout)
            if pid is not None and pid == self._kodi_pid:
                return True
            if _WM_CLASS_KODI_RE.search(info_proc.stdout):
                return True
            return False
        except Exception:
            return True
