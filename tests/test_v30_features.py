import json
import pathlib
import sys
import xml.etree.ElementTree as ET

ADDON_LIB = pathlib.Path(__file__).resolve().parent.parent / "service.kodi.orca" / "resources" / "lib"
if str(ADDON_LIB) not in sys.path:
    sys.path.insert(0, str(ADDON_LIB))

from audio_description import (
    AudioDescriptionPreferer,
    find_audio_description_index,
    is_audio_description_stream,
)
from diagnostics import build_diagnostics_text, save_diagnostics_report
from keymap_manager import KEYMAP_FILENAME
from reader import KodiReader
from settings import ReaderSettings
from window_focus import WindowFocusWatcher, parse_active_window_id, parse_window_pid


def _make_rpc_executor(responses: dict):
    calls = []

    def _exec(cmd: str) -> str:
        payload = json.loads(cmd)
        method = payload["method"]
        calls.append((method, payload.get("params", {})))
        result = responses.get(method, {})
        return json.dumps({"jsonrpc": "2.0", "id": 1, "result": result})

    return _exec, calls


class _FakeProvider:
    def __init__(self, labels: dict[str, str], vis: dict[str, bool] | None = None):
        self.labels = labels
        self.vis = vis or {}

    def get_info_label(self, expr: str) -> str:
        return self.labels.get(expr, "")

    def get_cond_visibility(self, cond: str) -> bool:
        return bool(self.vis.get(cond, False))


def test_is_audio_description_stream_variants():
    assert is_audio_description_stream({"index": 1, "name": "English (Audio Description)"})
    assert is_audio_description_stream({"index": 1, "name": "Descriptive Audio"})
    assert is_audio_description_stream({"index": 1, "name": "English [AD]"})
    assert is_audio_description_stream({"index": 1, "name": "en-AD"})
    assert is_audio_description_stream({"index": 1, "name": "Narration"})
    assert is_audio_description_stream({"index": 1, "name": "Track 2", "isvisualimpaired": True})
    assert not is_audio_description_stream({"index": 0, "name": "English 5.1 Surround"})
    assert not is_audio_description_stream({"index": 0, "name": "Hindi Stereo"})
    assert not is_audio_description_stream({"index": 0, "name": "Adventure Mix"})


def test_find_audio_description_index():
    streams = [
        {"index": 0, "name": "English 5.1"},
        {"index": 1, "name": "English Audio Description"},
    ]
    assert find_audio_description_index(streams, current_index=0) == (1, False)
    assert find_audio_description_index(streams, current_index=1) == (1, True)
    assert find_audio_description_index([streams[0]], current_index=0) == (None, False)


def test_audio_description_preferer_switches_once_and_announces():
    spoken = []
    exec_fn, calls = _make_rpc_executor(
        {
            "Player.GetItem": {"item": {"file": "/movies/example.mkv", "title": "Example"}},
            "Player.GetProperties": {
                "audiostreams": [
                    {"index": 0, "name": "English"},
                    {"index": 2, "name": "English (AD)"},
                ],
                "currentaudiostream": {"index": 0},
            },
            "Player.SetAudioStream": "OK",
        }
    )
    preferer = AudioDescriptionPreferer(
        speak=lambda text, **kw: spoken.append((text, kw)),
        enabled=True,
        executor=exec_fn,
    )
    assert preferer.check_and_select() is True
    assert spoken == [("Audio description enabled", {"interrupt": False, "important": True})]
    assert any(m == "Player.SetAudioStream" and p["stream"] == 2 for m, p in calls)

    # Second call for the same media file does not switch again
    calls.clear()
    assert preferer.check_and_select() is False
    assert not any(m == "Player.SetAudioStream" for m, _ in calls)

    # Reset allows re-evaluation for a new play
    preferer.reset()
    assert preferer.check_and_select() is True


def test_audio_description_preferer_skips_when_already_selected_or_single_track():
    spoken = []
    exec_single, calls_single = _make_rpc_executor(
        {
            "Player.GetItem": {"item": {"file": "/movies/one.mkv"}},
            "Player.GetProperties": {
                "audiostreams": [{"index": 0, "name": "English (AD)"}],
                "currentaudiostream": {"index": 0},
            },
        }
    )
    p1 = AudioDescriptionPreferer(lambda t, **kw: spoken.append(t), executor=exec_single)
    assert p1.check_and_select() is False
    assert not any(m == "Player.SetAudioStream" for m, _ in calls_single)

    exec_cur, calls_cur = _make_rpc_executor(
        {
            "Player.GetItem": {"item": {"file": "/movies/two.mkv"}},
            "Player.GetProperties": {
                "audiostreams": [
                    {"index": 0, "name": "English"},
                    {"index": 1, "name": "English AD"},
                ],
                "currentaudiostream": {"index": 1},
            },
        }
    )
    p2 = AudioDescriptionPreferer(lambda t, **kw: spoken.append(t), executor=exec_cur)
    assert p2.check_and_select() is False
    assert spoken == []
    assert not any(m == "Player.SetAudioStream" for m, _ in calls_cur)


def test_audio_description_preferer_disabled():
    exec_fn, calls = _make_rpc_executor({})
    p = AudioDescriptionPreferer(lambda *a, **kw: None, enabled=False, executor=exec_fn)
    assert p.check_and_select() is False
    assert calls == []


def test_window_focus_parsers():
    assert parse_active_window_id("_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00004") == "0x3a00004"
    assert parse_active_window_id("_NET_ACTIVE_WINDOW(WINDOW): window id # 0x0") is None
    assert parse_active_window_id("") is None
    assert parse_window_pid("_NET_WM_PID(CARDINAL) = 12345\nWM_CLASS(STRING) = \"Kodi\"") == 12345
    assert parse_window_pid("WM_CLASS(STRING) = \"firefox\"") is None


def test_window_focus_watcher_disabled_and_wayland_fallback(monkeypatch):
    watcher = WindowFocusWatcher(enabled=False)
    assert watcher.is_kodi_focused() is True

    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    wl_watcher = WindowFocusWatcher(enabled=True)
    assert wl_watcher.supported is False
    assert wl_watcher.is_kodi_focused() is True


def test_window_focus_watcher_caches_result(monkeypatch):
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    watcher = WindowFocusWatcher(enabled=True, cache_ttl_sec=10.0)
    if not watcher.supported:
        return
    calls = {"n": 0}

    def _fake_query():
        calls["n"] += 1
        return False

    monkeypatch.setattr(watcher, "_query_x11_focus", _fake_query)
    assert watcher.is_kodi_focused() is False
    assert watcher.is_kodi_focused() is False
    assert calls["n"] == 1


def test_diagnostics_redacts_secrets_and_saves_atomic_0600(tmp_path):
    log_file = tmp_path / "kodi.log"
    log_file.write_text(
        "INFO: service.kodi.orca starting\n"
        "DEBUG: kodi_orca token=supersecret123 password: mypass api_key=abc999\n"
        "INFO: unrelated noise\n"
        "WARNING: Window Translator: Can't find window foo\n",
        encoding="utf-8",
    )
    report = build_diagnostics_text(
        version="3.0.0",
        backend="Linda",
        settings_summary={"brief_mode": True, "auto_audio_description": True},
        kodi_log_path=str(log_file),
    )
    assert "Add-on version: 3.0.0" in report
    assert "Active backend: Linda" in report
    assert "brief_mode: True" in report
    assert "supersecret123" not in report
    assert "mypass" not in report
    assert "abc999" not in report
    assert "token=[REDACTED]" in report
    assert "password: [REDACTED]" in report
    assert "api_key=[REDACTED]" in report
    assert "unrelated noise" not in report
    assert "Window Translator" in report

    dest = tmp_path / "diag.txt"
    save_diagnostics_report(str(dest), report)
    assert dest.read_text(encoding="utf-8") == report
    assert (dest.stat().st_mode & 0o777) == 0o600


def test_reader_brief_mode_hides_verbose_extras():
    labels = {
        "System.CurrentWindow": "Movies",
        "System.CurrentControlID": "50",
        "System.CurrentControl": "Big Buck Bunny",
        "ListItem.Label": "Big Buck Bunny",
        "ListItem.PlayCount": "1",
        "Container.CurrentItem": "2",
        "Container.NumItems": "10",
    }
    vis = {"ListItem.IsFolder": True}

    spoken_verbose = []
    r_verbose = KodiReader(
        provider=_FakeProvider(labels, vis),
        speak=lambda text, **kw: spoken_verbose.append(text),
        settings=ReaderSettings(brief_mode=False, speak_folder_type=True, speak_item_state=True, speak_list_count=True),
    )
    r_verbose.poll()
    assert any("folder" in t and "Watched" in t and "2 of 10" in t for t in spoken_verbose)

    spoken_brief = []
    r_brief = KodiReader(
        provider=_FakeProvider(labels, vis),
        speak=lambda text, **kw: spoken_brief.append(text),
        settings=ReaderSettings(brief_mode=True, speak_folder_type=True, speak_item_state=True, speak_list_count=True),
    )
    r_brief.poll()
    assert spoken_brief
    for t in spoken_brief:
        assert "folder" not in t
        assert "Watched" not in t
        assert "2 of 10" not in t


def test_reader_brief_mode_hides_pvr_list_count():
    labels = {
        "System.CurrentWindow": "TV channels",
        "System.CurrentControlID": "50",
        "System.CurrentControl": "News One",
        "ListItem.Label": "News One",
        "ListItem.ChannelNumberLabel": "101",
        "ListItem.ChannelName": "News One",
        "ListItem.Title": "Evening Bulletin",
        "Container.CurrentItem": "3",
        "Container.NumItems": "25",
    }
    spoken = []
    reader = KodiReader(
        provider=_FakeProvider(labels),
        speak=lambda text, **kw: spoken.append(text),
        settings=ReaderSettings(brief_mode=True, speak_pvr_details=True, speak_list_count=True),
    )
    reader.poll()
    assert any("Channel 101" in t and "News One" in t and "3 of 25" not in t for t in spoken)


def test_v30_keymap_and_version_and_hub_menu_alignment():
    root = pathlib.Path(__file__).resolve().parent.parent
    addon = root / "service.kodi.orca"
    addon_xml = ET.parse(addon / "addon.xml").getroot()
    assert addon_xml.attrib["version"] == "3.0.0"

    keymap = ET.parse(addon / "resources" / "keymap" / KEYMAP_FILENAME).getroot()
    actions = [el.text for el in keymap.iter() if el.text and "NotifyAll(" in el.text]
    assert any("TOGGLE_BRIEF" in a for a in actions)

    hub_src = (addon / "resources" / "lib" / "access_hub.py").read_text(encoding="utf-8")
    # Ensure every menu entry index 0..22 is handled in open_access_hub
    for idx in range(23):
        if idx == 0:
            assert "if idx == 0:" in hub_src
        else:
            assert f"elif idx == {idx}" in hub_src
