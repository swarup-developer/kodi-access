import json
import time

import pytest

from backup_restore import export_backup, import_backup
from channel_finder import (
    ChannelEntry,
    create_profile,
    delete_profile,
    filter_and_search_channels,
    get_profile_channels,
    list_profiles,
    toggle_channel_in_profile,
)
from epg_reminders import (
    EpgReminder,
    add_reminder,
    load_reminders,
    parse_kodi_timestamp,
    pop_due_reminders,
    remove_reminder,
)
from reader import KodiReader
from settings import ReaderSettings
from stream_health import (
    check_streams,
    is_known_dead,
    is_safe_stream_url,
    load_health_cache,
)
from subtitle_reader import SmartSubtitleReader, parse_subtitle_text


class FakeKodi:
    def __init__(self, info=None, vis=None):
        self.info = dict(info or {})
        self.vis = dict(vis or {})

    def get_info_label(self, label: str) -> str:
        return self.info.get(label, "")

    def get_cond_visibility(self, cond: str) -> bool:
        if " | " in cond:
            return any(bool(self.vis.get(p.strip(), False)) for p in cond.split(" | "))
        return bool(self.vis.get(cond, False))


def test_fullscreen_player_suppresses_stale_channel_list():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "Fullscreen video",
            "ListItem.Label": "DD National",
            "ListItem.ChannelNumberLabel": "101",
            "Container.CurrentItem": "1",
            "Container.NumItems": "20",
            "Player.Title": "DD National",
        },
        vis={
            "Player.HasMedia": True,
            "Player.Playing": True,
            "Window.IsActive(fullscreenvideo)": True,
        },
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    # Only playback status, NEVER the stale background channel list!
    assert spoken == [("Playing, DD National", False)]

    # Moving hidden background list item while fullscreen stays completely silent
    kodi.info["ListItem.Label"] = "Another Channel"
    kodi.info["Container.CurrentItem"] = "2"
    reader.poll()
    assert len(spoken) == 1


def test_video_osd_speaks_accessible_button_names():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "VideoOSD",
            "System.CurrentControl": "",
            "System.CurrentControlID": "602",
            "ListItem.Label": "Stale Channel",
        },
        vis={
            "Player.HasMedia": True,
            "Window.IsActive(fullscreenvideo)": True,
            "Window.IsActive(videoosd)": True,
        },
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken[-1] == ("Video controls, Play or Pause", True)

    kodi.info["System.CurrentControlID"] = "70046"
    reader.poll()
    assert spoken[-1] == ("Subtitles", True)

    kodi.info["System.CurrentControlID"] = "603"
    reader.poll()
    assert spoken[-1] == ("Stop", True)


def test_epg_reminders_lifecycle(tmp_path):
    path = str(tmp_path / "reminders.json")
    ts = parse_kodi_timestamp("2026-12-31 12:00:00")
    assert ts is not None
    rem = EpgReminder(channel_id=7, channel_name="DD News", title="Afternoon Show", start_ts=ts)
    assert add_reminder(path, rem) is True
    assert add_reminder(path, rem) is False  # duplicate skipped
    assert len(load_reminders(path)) == 1

    # Not due 10 minutes before
    assert pop_due_reminders(path, now=ts - 600.0) == []
    # Due 5 minutes before
    due = pop_due_reminders(path, now=ts - 290.0)
    assert len(due) == 1 and due[0].title == "Afternoon Show"
    # Won't fire twice
    assert pop_due_reminders(path, now=ts - 200.0) == []
    # Remove works
    assert remove_reminder(path, rem.key) is True
    assert load_reminders(path) == []


def test_stream_health_checker_and_ssrf_guard(tmp_path):
    assert is_safe_stream_url("https://example.com/live.m3u8") is True
    assert is_safe_stream_url("http://127.0.0.1/secret") is False
    assert is_safe_stream_url("http://169.254.169.254/latest/meta-data/") is False
    assert is_safe_stream_url("file:///etc/passwd") is False

    cache_path = str(tmp_path / "stream_health.json")
    alive, dead = check_streams(
        [("pvr:1", "https://good.example/a.m3u8"), ("pvr:2", "https://bad.example/b.m3u8")],
        cache_path=cache_path,
        prober=lambda u: (True, 200) if "good" in u else (False, 404),
    )
    assert (alive, dead) == (1, 1)
    cache = load_health_cache(cache_path)
    assert is_known_dead(cache, "pvr:2") is True
    assert is_known_dead(cache, "pvr:1") is False

    channels = [
        ChannelEntry(label="Good TV", channel_id=1),
        ChannelEntry(label="Dead TV", channel_id=2),
    ]
    visible = filter_and_search_channels(channels, health_cache=cache, hide_dead=True)
    assert [c.label for c in visible] == ["Good TV"]


def test_zapping_profiles_crud(tmp_path):
    state = str(tmp_path / "channels.json")
    assert create_profile(state, "Morning News") is True
    assert create_profile(state, "Morning News") is False
    ch = ChannelEntry(label="DD News", channel_id=7, categories=("News",))
    assert toggle_channel_in_profile(state, "Morning News", ch) is True
    assert list_profiles(state) == [("Morning News", 1)]
    assert [c.label for c in get_profile_channels(state, "Morning News")] == ["DD News"]
    assert toggle_channel_in_profile(state, "Morning News", ch) is False
    assert get_profile_channels(state, "Morning News") == []
    assert delete_profile(state, "Morning News") is True
    assert list_profiles(state) == []


def test_smart_subtitle_reader_parses_and_ducks(tmp_path):
    srt = """1
00:00:01,000 --> 00:00:03,000
<i>Hello world!</i>

2
00:00:04,500 --> 00:00:06,000
{\\an8}Second line.
"""
    cues = parse_subtitle_text(srt)
    assert len(cues) == 2
    assert cues[0].text == "Hello world!"
    assert cues[1].text == "Second line."

    media = tmp_path / "movie.mp4"
    media.write_bytes(b"video")
    sub = tmp_path / "movie.srt"
    sub.write_text(srt, encoding="utf-8")

    volumes = []
    spoken = []
    cur_sec = [2.0]

    def fake_rpc(raw_req: str) -> str:
        req = json.loads(raw_req)
        m = req["method"]
        if m == "Player.GetProperties":
            return json.dumps(
                {
                    "result": {
                        "speed": 1,
                        "time": {"hours": 0, "minutes": 0, "seconds": int(cur_sec[0]), "milliseconds": 0},
                    }
                }
            )
        if m == "Player.GetItem":
            return json.dumps({"result": {"item": {"file": str(media)}}})
        if m == "Application.GetProperties":
            return json.dumps({"result": {"volume": 80, "muted": False}})
        if m == "Application.SetVolume":
            volumes.append(req["params"]["volume"])
            return json.dumps({"result": req["params"]["volume"]})
        return json.dumps({"result": {}})

    sr = SmartSubtitleReader(
        lambda t, interrupt=True, remember=False: spoken.append(t),
        enabled=True,
        duck_volume=True,
        duck_percent=50,
        executor=fake_rpc,
    )
    sr.tick()
    assert spoken == ["Hello world!"]
    assert volumes == [40]  # ducked from 80 -> 40

    cur_sec[0] = 7.0
    sr.tick()
    assert volumes[-1] == 80  # restored back to 80!


def test_backup_export_and_restore(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "channels.json").write_text(
        json.dumps({"favorites": [{"label": "DD News"}], "recents": [], "profiles": {"News": []}}),
        encoding="utf-8",
    )

    class FakeAddon:
        def __init__(self):
            self.data = {"backend": "orca", "speech_rate": "20"}

        def getSetting(self, k):
            return self.data.get(k, "")

        def setSetting(self, k, v):
            self.data[k] = v

    src_addon = FakeAddon()
    backup_file = str(tmp_path / "backup.json")
    export_backup(str(profile), backup_file, addon=src_addon, version="2.2.0")

    target_profile = tmp_path / "restored"
    dst_addon = FakeAddon()
    dst_addon.data = {}
    n_files, n_settings = import_backup(backup_file, str(target_profile), addon=dst_addon)
    assert n_files == 1
    assert n_settings == 2
    assert dst_addon.data["backend"] == "orca"
    assert (target_profile / "channels.json").is_file()

    # Reject wrong addon_id
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"addon_id": "other", "schema_version": 1}), encoding="utf-8")
    with pytest.raises(ValueError, match="Kodi Access"):
        import_backup(str(bad), str(target_profile))
