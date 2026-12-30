"""Asynchronous speech queue with latest-wins interruption and backend fallback."""

from __future__ import annotations

import logging
import queue
import threading
from dataclasses import dataclass

from .base import SpeechBackend
from .espeak_backend import EspeakBackend
from .orca_backend import OrcaBackend
from .speechd_backend import SpeechDispatcherBackend

LOGGER = logging.getLogger("kodi_orca.speech_manager")


@dataclass(frozen=True)
class _Utterance:
    text: str
    interrupt: bool


class SpeechManager:
    """Manages speech backends and delivers utterances from a worker thread.

    Interrupting announcements drop any queued stale focus changes so rapid
    navigation stays crisp and responsive.
    """

    def __init__(
        self,
        mode: str = "auto",
        rate: int = 0,
        *,
        backends: list[SpeechBackend] | None = None,
    ) -> None:
        self._mode = mode or "auto"
        self._rate = rate
        self._lock = threading.Lock()
        self._last_text = ""
        self._stop_event = threading.Event()
        self._queue: queue.Queue[_Utterance | None] = queue.Queue()
        self._active_backend_name = ""

        if backends is not None:
            self._backends = list(backends)
        else:
            self._backends = [
                OrcaBackend(),
                SpeechDispatcherBackend(rate=rate),
                EspeakBackend(rate=rate),
            ]

        self._worker = threading.Thread(
            target=self._run_loop,
            name="kodi-orca-speech",
            daemon=True,
        )
        self._worker.start()

    @property
    def last_text(self) -> str:
        with self._lock:
            return self._last_text

    @property
    def active_backend_name(self) -> str:
        with self._lock:
            return self._active_backend_name

    def configure(self, mode: str, rate: int) -> None:
        with self._lock:
            self._mode = mode or "auto"
            self._rate = rate
        for backend in self._backends:
            backend.set_rate(rate)

    def _ordered_backends(self) -> list[SpeechBackend]:
        with self._lock:
            mode = self._mode
        if mode == "auto":
            return list(self._backends)
        selected = [b for b in self._backends if b.name == mode]
        return selected if selected else list(self._backends)

    def _drain_pending(self) -> None:
        while True:
            try:
                item = self._queue.get_nowait()
                if item is None:
                    self._queue.put(None)
                    return
            except queue.Empty:
                return

    def speak(self, text: str, *, interrupt: bool = True, remember: bool = True) -> None:
        cleaned = (text or "").strip()
        if not cleaned or self._stop_event.is_set():
            return
        if remember:
            with self._lock:
                self._last_text = cleaned
        if interrupt:
            self._drain_pending()
        self._queue.put(_Utterance(text=cleaned, interrupt=interrupt))

    def repeat_last(self) -> bool:
        text = self.last_text
        if not text:
            return False
        self.speak(text, interrupt=True, remember=False)
        return True

    def stop(self) -> None:
        self._drain_pending()
        for backend in self._ordered_backends():
            try:
                backend.stop()
            except Exception:
                pass

    def _deliver(self, item: _Utterance) -> bool:
        for backend in self._ordered_backends():
            try:
                if not backend.is_available():
                    continue
                if backend.speak(item.text, interrupt=item.interrupt):
                    with self._lock:
                        self._active_backend_name = backend.name
                    return True
            except Exception as exc:
                LOGGER.debug("Backend %s failed: %s", backend.name, exc)
        return False

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                item = self._queue.get(timeout=0.25)
            except queue.Empty:
                continue
            if item is None:
                break
            self._deliver(item)

    def close(self) -> None:
        self._stop_event.set()
        self._drain_pending()
        self._queue.put(None)
        if self._worker.is_alive():
            self._worker.join(timeout=1.0)
        for backend in self._backends:
            try:
                backend.stop()
                backend.close()
            except Exception:
                pass
