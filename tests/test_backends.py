import time

from backends.base import SpeechBackend
from backends.manager import SpeechManager


class StubBackend(SpeechBackend):
    def __init__(self, name: str, available: bool = True, succeed: bool = True):
        self.name = name
        self.available = available
        self.succeed = succeed
        self.calls: list[tuple[str, bool]] = []
        self.stopped = 0
        self.rate = 0

    def is_available(self) -> bool:
        return self.available

    def speak(self, text: str, interrupt: bool = True) -> bool:
        self.calls.append((text, interrupt))
        return self.succeed

    def stop(self) -> None:
        self.stopped += 1

    def set_rate(self, rate: int) -> None:
        self.rate = rate


def _wait_until(pred, timeout=1.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return False


def test_auto_mode_prefers_first_available_backend():
    orca = StubBackend("orca", available=True, succeed=True)
    speechd = StubBackend("speechd", available=True, succeed=True)
    mgr = SpeechManager(mode="auto", backends=[orca, speechd])
    try:
        mgr.speak("Hello")
        assert _wait_until(lambda: len(orca.calls) == 1)
        assert orca.calls == [("Hello", True)]
        assert speechd.calls == []
        assert mgr.active_backend_name == "orca"
    finally:
        mgr.close()


def test_auto_mode_falls_back_when_orca_unavailable():
    orca = StubBackend("orca", available=False, succeed=False)
    speechd = StubBackend("speechd", available=True, succeed=True)
    mgr = SpeechManager(mode="auto", backends=[orca, speechd])
    try:
        mgr.speak("Fallback test")
        assert _wait_until(lambda: len(speechd.calls) == 1)
        assert speechd.calls == [("Fallback test", True)]
        assert mgr.active_backend_name == "speechd"
    finally:
        mgr.close()


def test_explicit_backend_selection_and_repeat():
    orca = StubBackend("orca")
    espeak = StubBackend("espeak-ng")
    mgr = SpeechManager(mode="espeak-ng", backends=[orca, espeak])
    try:
        mgr.speak("One")
        assert _wait_until(lambda: len(espeak.calls) == 1)
        assert orca.calls == []
        assert mgr.repeat_last() is True
        assert _wait_until(lambda: len(espeak.calls) == 2)
        assert espeak.calls[-1] == ("One", True)
        mgr.configure("orca", 25)
        assert orca.rate == 25
        assert espeak.rate == 25
    finally:
        mgr.close()
