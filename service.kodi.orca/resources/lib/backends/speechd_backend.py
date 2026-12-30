"""Speech Dispatcher backend (Python ``speechd`` with ``spd-say`` CLI fallback)."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import time
from typing import Any

from .base import SpeechBackend

LOGGER = logging.getLogger("kodi_orca.backend.speechd")

_FAILURE_BACKOFF_SEC = 5.0
_PUNCTUATION_MODES = ("none", "some", "all")


def _speechd_socket_exists() -> bool:
    """Return True if a local Speech Dispatcher Unix socket appears present."""
    addr = os.environ.get("SPEECHD_ADDRESS", "")
    if addr.startswith("unix_socket:"):
        sock_path = addr[len("unix_socket:") :]
        return bool(sock_path) and os.path.exists(sock_path)
    if addr.startswith("inet_socket:"):
        return True
    candidates = []
    xdg_runtime = os.environ.get("XDG_RUNTIME_DIR")
    if xdg_runtime:
        candidates.append(os.path.join(xdg_runtime, "speech-dispatcher", "speechd.sock"))
    candidates.append(os.path.expanduser("~/.speech-dispatcher/pid/speechd.sock"))
    candidates.append(f"/run/user/{os.getuid()}/speech-dispatcher/speechd.sock")
    return any(os.path.exists(p) for p in candidates)


class SpeechDispatcherBackend(SpeechBackend):
    """Speak via Speech Dispatcher."""

    name = "speechd"

    def __init__(self, rate: int = 0, punctuation: str = "some") -> None:
        self._lock = threading.Lock()
        self._rate = max(-100, min(100, int(rate)))
        self._punctuation = punctuation if punctuation in _PUNCTUATION_MODES else "some"
        self._client: Any = None
        self._last_fail_time = 0.0
        self._spd_say: str | None = shutil.which("spd-say")
        self._speechd_mod: Any = None
        try:
            import speechd  # type: ignore[import-not-found]

            self._speechd_mod = speechd
        except Exception as exc:
            LOGGER.info("Python speechd module unavailable (%s); using spd-say CLI", exc)

    def _punctuation_enum(self) -> Any:
        mod = self._speechd_mod
        if mod is None:
            return None
        mapping = {
            "none": mod.PunctuationMode.NONE,
            "some": mod.PunctuationMode.SOME,
            "all": mod.PunctuationMode.ALL,
        }
        return mapping.get(self._punctuation, mod.PunctuationMode.SOME)

    def _in_backoff(self) -> bool:
        return (time.monotonic() - self._last_fail_time) < _FAILURE_BACKOFF_SEC

    def _mark_failed(self) -> None:
        self._client = None
        self._last_fail_time = time.monotonic()

    def _ensure_client(self) -> Any:
        if self._speechd_mod is None or self._in_backoff():
            return None
        if self._client is None:
            try:
                client = self._speechd_mod.SSIPClient("kodi-orca-reader")
                punct = self._punctuation_enum()
                if punct is not None:
                    client.set_punctuation(punct)
                client.set_rate(self._rate)
                self._client = client
                self._last_fail_time = 0.0
            except Exception as exc:
                LOGGER.debug("Failed to connect to speech-dispatcher: %s", exc)
                self._mark_failed()
        return self._client

    def is_available(self) -> bool:
        with self._lock:
            if self._ensure_client() is not None:
                return True
            if self._in_backoff():
                return False
            return self._spd_say is not None and _speechd_socket_exists()

    def set_rate(self, rate: int) -> None:
        with self._lock:
            self._rate = max(-100, min(100, int(rate)))
            if self._client is not None:
                try:
                    self._client.set_rate(self._rate)
                except Exception:
                    self._mark_failed()

    def set_punctuation(self, mode: str) -> None:
        normalized = mode if mode in _PUNCTUATION_MODES else "some"
        with self._lock:
            self._punctuation = normalized
            if self._client is not None:
                try:
                    punct = self._punctuation_enum()
                    if punct is not None:
                        self._client.set_punctuation(punct)
                except Exception:
                    self._mark_failed()

    def stop(self) -> None:
        with self._lock:
            if self._client is not None:
                try:
                    self._client.cancel()
                    return
                except Exception:
                    self._mark_failed()
            if self._spd_say and not self._in_backoff() and _speechd_socket_exists():
                try:
                    subprocess.run(
                        [self._spd_say, "-S"],
                        capture_output=True,
                        timeout=1.0,
                        check=False,
                    )
                except Exception:
                    self._mark_failed()

    def speak(self, text: str, interrupt: bool = True) -> bool:
        cleaned = text.strip()
        if not cleaned:
            return True
        with self._lock:
            client = self._ensure_client()
            if client is not None:
                try:
                    if interrupt:
                        client.cancel()
                    client.speak(cleaned)
                    return True
                except Exception as exc:
                    LOGGER.debug("speechd speak failed: %s", exc)
                    self._mark_failed()
            if self._spd_say and not self._in_backoff() and _speechd_socket_exists():
                try:
                    if interrupt:
                        subprocess.run(
                            [self._spd_say, "-S"],
                            capture_output=True,
                            timeout=0.5,
                            check=False,
                        )
                    proc = subprocess.run(
                        [
                            self._spd_say,
                            "-r",
                            str(self._rate),
                            "-m",
                            self._punctuation,
                            "--",
                            cleaned,
                        ],
                        capture_output=True,
                        timeout=1.5,
                        check=False,
                    )
                    if proc.returncode == 0:
                        self._last_fail_time = 0.0
                        return True
                    self._mark_failed()
                except Exception as exc:
                    LOGGER.debug("spd-say failed: %s", exc)
                    self._mark_failed()
            return False

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None
