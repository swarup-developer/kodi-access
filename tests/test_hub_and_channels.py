import json
import pathlib
import xml.etree.ElementTree as ET

from access_hub import fetch_continue_watching, search_media_items
from addon_manager import fetch_addons, search_addons, set_addon_enabled
from channel_finder import (
    ChannelEntry,
    filter_and_search_channels,
    list_categories,
    load_channel_state,
    load_pvr_channels,
    parse_m3u_text,
    record_recent,
    toggle_favorite,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADDON = ROOT / "service.kodi.orca"


def test_addon_xml_has_script_entrypoint():
    root = ET.parse(ADDON / "addon.xml").getroot()
    script_ext = root.find("extension[@point='xbmc.python.script']")
    assert script_ext is not None
    assert (ADDON / script_ext.attrib["library"]).is_file()


def test_parse_m3u_text_handles_multiple_groups_and_skips_unsafe_schemes():
    m3u = """#EXTM3U
#EXTINF:-1 tvg-chno="101" group-title="News;National",DD News
https://example.com/ddnews.m3u8
#EXTINF:-1 group-title="Entertainment",Bad Entry
file:///etc/passwd
#EXTINF:-1 group-title="Kids",Kids Public
http://example.com/kids.m3u8
"""
    channels = parse_m3u_text(m3u)
    assert len(channels) == 2
    assert channels[0].label == "DD News"
    assert channels[0].number == "101"
    assert channels[0].categories == ("News", "National")
    assert channels[1].label == "Kids Public"


def test_channel_categories_search_ranking_favorites_and_recents(tmp_path):
    channels = [
        ChannelEntry(label="News 24", number="1", categories=("News",), now_playing="Prime Time"),
        ChannelEntry(label="Sports Live", number="2", categories=("Sports",), now_playing="Cricket Match"),
        ChannelEntry(label="National News", number="3", categories=("News", "General")),
        ChannelEntry(label="Music Hits", number="4", categories=("Music",)),
    ]
    cats = dict(list_categories(channels))
    assert cats["News"] == 2
    assert cats["Sports"] == 1

    # Filter by category
    news_only = filter_and_search_channels(channels, category="News")
    assert [c.label for c in news_only] == ["National News", "News 24"]

    # Search ranks prefix match ahead of substring match
    hits = filter_and_search_channels(channels, query="news")
    assert hits[0].label == "News 24"
    assert hits[1].label == "National News"

    # Search matches EPG now-playing program
    epg_hits = filter_and_search_channels(channels, query="cricket")
    assert [c.label for c in epg_hits] == ["Sports Live"]

    # Favorites toggle & Recents persistence
    state_file = str(tmp_path / "channels.json")
    assert toggle_favorite(state_file, channels[0]) is True
    assert len(load_channel_state(state_file)["favorites"]) == 1
    assert toggle_favorite(state_file, channels[0]) is False
    assert len(load_channel_state(state_file)["favorites"]) == 0

    record_recent(state_file, channels[1])
    record_recent(state_file, channels[0])
    record_recent(state_file, channels[1])
    recs = load_channel_state(state_file)["recents"]
    assert [r["label"] for r in recs] == ["Sports Live", "News 24"]


def test_load_pvr_channels_via_jsonrpc():
    def fake_rpc(raw_req: str) -> str:
        req = json.loads(raw_req)
        method = req["method"]
        if method == "PVR.GetChannelGroups":
            return json.dumps(
                {
                    "result": {
                        "channelgroups": [
                            {"channelgroupid": 1, "label": "All channels"},
                            {"channelgroupid": 2, "label": "News"},
                        ]
                    }
                }
            )
        if method == "PVR.GetChannels":
            return json.dumps(
                {
                    "result": {
                        "channels": [
                            {
                                "channelid": 42,
                                "channelnumber": 7,
                                "label": "DD News",
                                "broadcastnow": {"title": "Morning Bulletin"},
                                "broadcastnext": {"title": "Weather"},
                            }
                        ]
                    }
                }
            )
        return json.dumps({"result": {}})

    channels = load_pvr_channels(executor=fake_rpc)
    assert len(channels) == 1
    assert channels[0].label == "DD News"
    assert channels[0].categories == ("News",)
    assert channels[0].now_playing == "Morning Bulletin"


def test_addon_manager_and_media_hub_jsonrpc():
    def fake_rpc(raw_req: str) -> str:
        req = json.loads(raw_req)
        m = req["method"]
        if m == "Addons.GetAddons":
            return json.dumps(
                {
                    "result": {
                        "addons": [
                            {"addonid": "pvr.iptvsimple", "name": "IPTV Simple Client", "version": "21.0", "enabled": True},
                            {"addonid": "service.old", "name": "Old Service", "version": "1.0", "enabled": False},
                        ]
                    }
                }
            )
        if m == "Addons.SetAddonEnabled":
            return json.dumps({"result": "OK"})
        if m == "VideoLibrary.GetMovies":
            return json.dumps({"result": {"movies": [{"movieid": 10, "label": "Sample Film", "year": 2024}]}})
        if m == "VideoLibrary.GetEpisodes":
            return json.dumps(
                {
                    "result": {
                        "episodes": [
                            {"episodeid": 5, "showtitle": "Show", "season": 1, "episode": 2, "label": "Pilot"}
                        ]
                    }
                }
            )
        if m == "AudioLibrary.GetSongs":
            return json.dumps({"result": {"songs": [{"songid": 3, "label": "Track One", "artist": ["Artist"]}]}})
        return json.dumps({"result": {}})

    addons = fetch_addons(executor=fake_rpc)
    assert len(addons) == 2
    assert search_addons(addons, "iptv")[0].addon_id == "pvr.iptvsimple"
    assert "disabled" in addons[1].display_label()
    assert set_addon_enabled("service.old", True, executor=fake_rpc) is True

    media = search_media_items("sample", executor=fake_rpc)
    assert any("Movie: Sample Film (2024)" == lbl for lbl, _ in media)
    assert any("Song: Track One by Artist" == lbl for lbl, _ in media)

    cont = fetch_continue_watching(executor=fake_rpc)
    assert len(cont) == 2
