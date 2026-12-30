"""Speech Dispatcher backend (Python ``speechd`` with ``spd-say`` CLI fallback)."""

from __future__ import annotations

import logging
import shutil
import subprocess
import threading
from typing import Any

from .base import SpeechBackend

LOGGER = logging.getLogger("kodi_orca.backend.speechd")


class SpeechDispatcherBackend(SpeechBackend):
    """Speak via Speech Dispatcher."""

    name = "speechd"

    def __init__(self, rate: int = 0) -> None:
        self._lock = threading.Lock()
        self._rate = max(-100, min(100, int(rate)))
        self._client: Any = None
        self._spd_say: str | None = shutil.which("spd-say")
        self._speechd_mod: Any = None
        try:
            import speechd  # type: ignore[import-not-found]

            self._speechd_mod = speechd
        except Exception as exc:
            LOGGER.info("Python speechd module unavailable (%s); using spd-say CLI", exc)

    def _ensure_client(self) -> Any:
        if self._speechd_mod is None:
            return None
        if self._client is None:
            try:
                client = self._speechd_mod.SSIPClient("kodi-orca-reader")
                client.set_punctuation(self._speechd_mod.PunctuationMode.NONE)
                client.set_rate(self._rate)
                self._client = client
            except Exception as exc:
                LOGGER.debug("Failed to connect to speech-dispatcher: %s", exc)
                self._client = None
        return self._client

    def is_available(self) -> bool:
        with self._lock:
            if self._ensure_client() is not None:
                return True
            return self._spd_say is not None

    def set_rate(self, rate: int) -> None:
        with self._lock:
            self._rate = max(-100, min(100, int(rate)))
            if self._client is not None:
                try:
                    self._client.set_rate(self._rate)
                except Exception:
                    self._client = None

    def stop(self) -> None:
        with self._lock:
            if self._client is not None:
                try:
                    self._client.cancel()
                    return
                except Exception:
                    self._client = None
            if self._spd_say:
                try:
                    subprocess.run(
                        [self._spd_say, "-S"],
                        capture_output=True,
                        timeout=1.0,
                        check=False,
                    )
                except Exception:
                    pass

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
                    self._client = None
            if self._spd_say:
                try:
                    if interrupt:
                        subprocess.run(
                            [self._spd_say, "-S"],
                            capture_output=True,
                            timeout=0.5,
                            check=False,
                        )
                    proc = subprocess.run(
                        [self._spd_say, "-r", str(self._rate), "--", cleaned],
                        capture_output=True,
                        timeout=1.5,
                        check=False,
                    )
                    return proc.returncode == 0
                except Exception as exc:
                    LOGGER.debug("spd-say failed: %s", exc)
            return False

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None
