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


def test_coalescing_interrupt_drops_stale_items():
    import threading

    started = threading.Event()
    gate = threading.Event()

    class BlockingBackend(StubBackend):
        def speak(self, text: str, interrupt: bool = True) -> bool:
            if not self.calls:
                started.set()
                gate.wait(timeout=1.0)
            return super().speak(text, interrupt)

    backend = BlockingBackend("orca")
    mgr = SpeechManager(mode="auto", backends=[backend])
    try:
        mgr.speak("First", interrupt=True)
        assert started.wait(timeout=1.0)
        # Queue several rapid focus changes while the first utterance is busy
        mgr.speak("Second", interrupt=True)
        mgr.speak("Third", interrupt=True)
        mgr.speak("Fourth", interrupt=True)
        gate.set()
        assert _wait_until(lambda: len(backend.calls) == 2)
        assert backend.calls[0][0] == "First"
        assert backend.calls[1][0] == "Fourth"
    finally:
        gate.set()
        mgr.close()


def test_linda_orca1_constants_and_message_limit():
    from backends.orca_backend import (
        MAX_MESSAGE_LENGTH,
        ORCA1_BUS_NAME,
        ORCA1_IFACE,
        ORCA1_OBJ_PATH,
        ORCA1_SPEECH_IFACE,
        ORCA1_SPEECH_MGR_PATH,
        ORCA_BUS_NAME,
        OrcaBackend,
    )

    assert ORCA_BUS_NAME == "org.gnome.Orca.Service"
    assert ORCA1_BUS_NAME == "org.gnome.Orca1.Service"
    assert ORCA1_OBJ_PATH == "/org/gnome/Orca1/Service"
    assert ORCA1_IFACE == "org.gnome.Orca1.Service"
    assert ORCA1_SPEECH_MGR_PATH == "/org/gnome/Orca1/Service/SpeechManager"
    assert ORCA1_SPEECH_IFACE == "org.gnome.Orca1.SpeechManager"
    assert MAX_MESSAGE_LENGTH == 10_000
    b = OrcaBackend()
    try:
        # Must expose both proxy slots for Linda handover compatibility
        assert hasattr(b, "_orca_proxy")
        assert hasattr(b, "_orca1_proxy")
    finally:
        b.close()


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


def test_important_queue_survives_focus_interrupts_and_stop_targets_active():
    import threading

    started = threading.Event()
    gate = threading.Event()

    class BlockingBackend(StubBackend):
        def speak(self, text: str, interrupt: bool = True) -> bool:
            if not self.calls:
                started.set()
                gate.wait(timeout=1.0)
            return super().speak(text, interrupt)

    orca = BlockingBackend("orca")
    espeak = StubBackend("espeak-ng")
    mgr = SpeechManager(mode="auto", backends=[orca, espeak])
    try:
        mgr.speak("Kodi Orca Reader ready", interrupt=False, important=True)
        assert started.wait(timeout=1.0)
        mgr.speak("Notification, Saved", interrupt=False, important=True)
        mgr.speak("Home, Movies", interrupt=True)
        gate.set()
        assert _wait_until(lambda: len(orca.calls) == 3)
        texts = [c[0] for c in orca.calls]
        assert "Kodi Orca Reader ready" in texts
        assert "Notification, Saved" in texts
        assert "Home, Movies" in texts

        mgr.stop()
        assert orca.stopped == 1
        assert espeak.stopped == 0
    finally:
        gate.set()
        mgr.close()
