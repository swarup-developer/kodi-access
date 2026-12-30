"""eSpeak-NG / eSpeak fallback backend with zombie-free process management."""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading

from .base import SpeechBackend

LOGGER = logging.getLogger("kodi_orca.backend.espeak")


class EspeakBackend(SpeechBackend):
    """Speak directly using ``espeak-ng`` (or ``espeak``)."""

    name = "espeak-ng"

    def __init__(self, rate: int = 0) -> None:
        self._lock = threading.Lock()
        self._rate = max(-100, min(100, int(rate)))
        self._binary = shutil.which("espeak-ng") or shutil.which("espeak")
        self._proc: subprocess.Popen[bytes] | None = None

    def _wpm(self) -> int:
        # Map -100..100 -> 80..330 wpm (default ~190 wpm at 0)
        return max(80, min(400, int(190 + self._rate * 1.4)))

    def is_available(self) -> bool:
        return self._binary is not None

    def set_rate(self, rate: int) -> None:
        with self._lock:
            self._rate = max(-100, min(100, int(rate)))

    def _reap_locked(self) -> None:
        if self._proc is not None and self._proc.poll() is not None:
            self._proc = None

    def _terminate_locked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=0.2)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=0.2)
                except Exception:
                    pass

    def stop(self) -> None:
        with self._lock:
            self._terminate_locked()

    def speak(self, text: str, interrupt: bool = True) -> bool:
        cleaned = text.strip()
        if not cleaned or not self._binary:
            return False
        with self._lock:
            if interrupt:
                self._terminate_locked()
            else:
                self._reap_locked()
                if self._proc is not None:
                    try:
                        self._proc.wait(timeout=2.0)
                    except Exception:
                        self._terminate_locked()
            try:
                self._proc = subprocess.Popen(
                    [self._binary, "-s", str(self._wpm()), "--", cleaned],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except Exception as exc:
                LOGGER.debug("espeak-ng spawn failed: %s", exc)
                self._proc = None
                return False

    def close(self) -> None:
        self.stop()
