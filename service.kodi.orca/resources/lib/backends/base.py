"""Abstract interface for speech backends."""

from __future__ import annotations

from abc import ABC, abstractmethod


class SpeechBackend(ABC):
    """Minimal synchronous interface implemented by every speech backend."""

    name: str = "base"

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if this backend can currently accept speech."""

    @abstractmethod
    def speak(self, text: str, interrupt: bool = True) -> bool:
        """Speak ``text``. Return True if delivered successfully."""

    @abstractmethod
    def stop(self) -> None:
        """Interrupt any currently speaking utterance."""

    def set_rate(self, rate: int) -> None:
        """Optional speech rate adjustment (-100..100)."""

    def set_punctuation(self, mode: str) -> None:
        """Optional punctuation verbosity ('none', 'some', 'all')."""

    def close(self) -> None:
        """Release any held resources."""
