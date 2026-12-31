"""Ultra-responsive coalescing speech manager with automatic backend fallback.

Uses a ``threading.Condition`` with a single latest-wins interrupt slot and a
bounded FIFO queue for non-interrupting notifications so rapid navigation never
builds up backlog or drops notifications.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from typing import Callable

from .base import SpeechBackend
from .espeak_backend import EspeakBackend
from .orca_backend import OrcaBackend
from .speechd_backend import SpeechDispatcherBackend

LOGGER = logging.getLogger("kodi_orca.speech_manager")

_MAX_QUEUED = 32


class SpeechManager:
    """Dispatches speech from a dedicated worker thread with minimal latency."""

    def __init__(
        self,
        mode: str = "auto",
        rate: int = 0,
        punctuation: str = "some",
        *,
        backends: list[SpeechBackend] | None = None,
        on_speech: Callable[[str], None] | None = None,
        on_stop: Callable[[], None] | None = None,
    ) -> None:
        self._mode = mode or "auto"
        self._rate = rate
        self._punctuation = punctuation or "some"
        self._on_speech = on_speech
        self._on_stop = on_stop
        self._cond = threading.Condition()
        self._closing = False
        self._last_text = ""
        self._active_backend_name = ""
        self._used_backends: set[str] = set()
        self._pending_interrupt: str | None = None
        self._pending_important: deque[str] = deque(maxlen=_MAX_QUEUED)
        self._pending_queued: deque[str] = deque(maxlen=_MAX_QUEUED)

        if backends is not None:
            self._backends = list(backends)
        else:
            self._backends = [
                OrcaBackend(),
                SpeechDispatcherBackend(rate=rate, punctuation=self._punctuation),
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
        with self._cond:
            return self._last_text

    @property
    def active_backend_name(self) -> str:
        with self._cond:
            return self._active_backend_name

    def configure(self, mode: str, rate: int, punctuation: str | None = None) -> None:
        with self._cond:
            self._mode = mode or "auto"
            self._rate = rate
            if punctuation is not None:
                self._punctuation = punctuation
            punct = self._punctuation
        for backend in self._backends:
            backend.set_rate(rate)
            backend.set_punctuation(punct)

    def _ordered_backends(self) -> list[SpeechBackend]:
        with self._cond:
            mode = self._mode
        if mode == "auto":
            return list(self._backends)
        selected = [b for b in self._backends if b.name == mode]
        return selected if selected else list(self._backends)

    def speak(
        self,
        text: str,
        *,
        interrupt: bool = True,
        remember: bool = True,
        important: bool = False,
    ) -> None:
        cleaned = (text or "").strip()
        if not cleaned:
            return
        with self._cond:
            if self._closing:
                return
            if remember:
                self._last_text = cleaned
            if important:
                # Protected queue: never wiped out by subsequent focus interrupts.
                self._pending_important.append(cleaned)
            elif interrupt:
                # Coalesce rapid focus changes: keep only the newest utterance
                # and drop stale queued focus items so speech stays instant.
                self._pending_queued.clear()
                self._pending_interrupt = cleaned
            else:
                self._pending_queued.append(cleaned)
            self._cond.notify()

    def repeat_last(self) -> bool:
        text = self.last_text
        if not text:
            return False
        self.speak(text, interrupt=True, remember=False)
        return True

    def _active_or_used_backends(self, *, active_only: bool) -> list[SpeechBackend]:
        with self._cond:
            active_name = self._active_backend_name
            used_names = set(self._used_backends)
            mode = self._mode
        if active_only:
            target_names = {active_name} if active_name else ({mode} if mode != "auto" else set())
        else:
            target_names = used_names | ({active_name} if active_name else set())
        return [b for b in self._backends if b.name in target_names]

    def stop(self) -> None:
        with self._cond:
            self._pending_interrupt = None
            self._pending_important.clear()
            self._pending_queued.clear()
            self._cond.notify()
        for backend in self._active_or_used_backends(active_only=True):
            try:
                backend.stop()
            except Exception:
                pass
        if self._on_stop is not None:
            try:
                self._on_stop()
            except Exception:
                pass

    def _deliver(self, text: str, interrupt: bool) -> bool:
        for backend in self._ordered_backends():
            try:
                if not backend.is_available():
                    continue
                if backend.speak(text, interrupt=interrupt):
                    with self._cond:
                        self._active_backend_name = backend.name
                        self._used_backends.add(backend.name)
                    if self._on_speech is not None:
                        try:
                            self._on_speech(text)
                        except Exception:
                            pass
                    return True
            except Exception as exc:
                LOGGER.debug("Backend %s failed: %s", backend.name, exc)
        return False

    def _run_loop(self) -> None:
        while True:
            with self._cond:
                while (
                    not self._closing
                    and self._pending_interrupt is None
                    and not self._pending_important
                    and not self._pending_queued
                ):
                    self._cond.wait(timeout=0.5)
                if self._closing:
                    return
                if self._pending_important:
                    text = self._pending_important.popleft()
                    interrupt = False
                elif self._pending_interrupt is not None:
                    text = self._pending_interrupt
                    self._pending_interrupt = None
                    interrupt = True
                else:
                    text = self._pending_queued.popleft()
                    interrupt = False
            self._deliver(text, interrupt)

    def close(self) -> None:
        with self._cond:
            self._closing = True
            self._pending_interrupt = None
            self._pending_important.clear()
            self._pending_queued.clear()
            self._cond.notify_all()
        if self._worker.is_alive():
            self._worker.join(timeout=1.0)
        for backend in self._active_or_used_backends(active_only=False):
            try:
                backend.stop()
                backend.close()
            except Exception:
                pass
