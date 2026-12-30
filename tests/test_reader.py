from reader import KodiReader
from settings import ReaderSettings


class FakeKodi:
    def __init__(self, info=None, vis=None):
        self.info = dict(info or {})
        self.vis = dict(vis or {})
        self.info_calls = 0
        self.vis_calls = 0

    def get_info_label(self, label: str) -> str:
        self.info_calls += 1
        return self.info.get(label, "")

    def get_cond_visibility(self, cond: str) -> bool:
        self.vis_calls += 1
        if " | " in cond:
            return any(bool(self.vis.get(part.strip(), False)) for part in cond.split(" | "))
        return bool(self.vis.get(cond, False))


def test_window_and_focus_deduplication_and_fast_path():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "Home",
            "ListItem.Label": "Movies",
            "Container.CurrentItem": "1",
            "Container.NumItems": "8",
            "System.CurrentControlID": "9000",
        }
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())

    reader.poll()
    assert spoken == [("Home, Movies, 1 of 8", True)]

    kodi.info_calls = 0
    kodi.vis_calls = 0
    reader.poll()  # idle fast-path tick
    assert len(spoken) == 1
    assert kodi.info_calls == 5
    assert kodi.vis_calls == 1

    kodi.info["ListItem.Label"] = "TV shows"
    kodi.info["Container.CurrentItem"] = "2"
    reader.poll()
    assert spoken[-1] == ("TV shows, 2 of 8", True)


def test_yesno_dialog_reads_heading_and_body():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "YesNo",
            "Control.GetLabel(1)": "Confirm uninstall",
            "Control.GetLabel(9)": "Remove this add-on?",
            "ListItem.Label": "Stale Background Item",
            "System.CurrentControl": "Yes",
            "System.CurrentControlID": "11",
        },
        vis={"Window.IsActive(yesnodialog)": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Confirm uninstall, Remove this add-on?, Yes", True)]


def test_dialog_fallback_title_when_label_missing():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "ContextMenu",
            "System.CurrentControl": "Play from here",
            "System.CurrentControlID": "1001",
        },
        vis={"Window.IsActive(contextmenu)": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Context menu, Play from here", True)]


def test_slider_dialog_announces_heading_and_updates():
    kodi = FakeKodi(
        info={
            "Control.GetLabel(10)": "Volume offset",
            "Control.GetLabel(11)": "10 dB",
        },
        vis={"Window.IsActive(sliderdialog)": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Volume offset, 10 dB", True)]

    kodi.info["Control.GetLabel(11)"] = "12 dB"
    reader.poll()
    assert spoken[-1] == ("12 dB", True)


def test_notification_is_non_interrupting():
    kodi = FakeKodi(
        info={
            "Control.GetLabel(401)": "Add-on updated",
            "Control.GetLabel(402)": "Installed v1.1.0",
        },
        vis={"Window.IsActive(notification)": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    reader.poll()
    assert spoken == [("Notification, Add-on updated, Installed v1.1.0", False)]


def test_virtual_keyboard_echoes_keys_and_masks_passwords():
    kodi = FakeKodi(
        info={
            "Control.GetLabel(311)": "Enter search",
            "Control.GetLabel(312)": "a",
            "System.CurrentControl": "a",
            "System.CurrentControlID": "10",
        },
        vis={"Window.IsActive(virtualkeyboard)": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken[0] == ("a", True)

    kodi.info["Control.GetLabel(312)"] = "ab"
    reader.poll()
    assert spoken[-1] == ("b", True)

    kodi.info["Control.GetLabel(312)"] = "****"
    reader.poll()
    assert spoken[-1] == ("star", True)

    # Moving to another key without editing text speaks the key
    kodi.info["System.CurrentControl"] = "Done"
    kodi.info["System.CurrentControlID"] = "300"
    reader.poll()
    assert spoken[-1] == ("Done", True)


def test_progress_dialog_respects_interval():
    now = [10.0]
    kodi = FakeKodi(
        info={
            "Control.GetLabel(1)": "Scanning library",
            "Control.GetLabel(2)": "Movies",
            "System.Progressbar": "25%",
        },
        vis={"Window.IsActive(progressdialog)": True},
    )
    spoken = []
    reader = KodiReader(
        kodi,
        lambda t, interrupt=True: spoken.append((t, interrupt)),
        ReaderSettings(progress_interval_sec=4),
        clock=lambda: now[0],
    )
    reader.poll()
    assert spoken == [("Scanning library, Movies, 25 percent", False)]

    now[0] = 11.0
    kodi.info["System.Progressbar"] = "30%"
    reader.poll()
    assert len(spoken) == 1  # throttled

    now[0] = 15.0
    reader.poll()
    assert spoken[-1] == ("Scanning library, Movies, 30 percent", False)


def test_playback_seek_and_extra_info():
    kodi = FakeKodi(
        info={
            "Player.Title": "Big Buck Bunny",
            "Player.Time": "01:10",
            "Player.Duration": "09:56",
            "ListItem.Label": "Big Buck Bunny",
            "ListItem.TVShowTitle": "Sample Show",
            "ListItem.Season": "2",
            "ListItem.Episode": "4",
            "ListItem.Year": "2008",
            "ListItem.PlayCount": "1",
            "ListItem.Plot": "A giant rabbit.",
        },
        vis={"Player.HasMedia": True, "Player.Playing": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Playing, Big Buck Bunny", False)]

    kodi.vis["Player.Seeking"] = True
    reader.poll()
    assert spoken[-1] == ("Seeking 01:10", True)

    reader.announce_playback_status()
    assert spoken[-1] == ("Playing, Big Buck Bunny, 01:10 of 09:56", True)

    reader.announce_extra_info()
    assert spoken[-1] == ("Big Buck Bunny, Sample Show, Season 2, Episode 4, 2008, A giant rabbit.", True)


def test_item_state_watched_and_broken():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "Add-ons",
            "ListItem.Label": "Old Plugin",
            "ListItem.Property(Addon.Broken)": "Incompatible",
            "ListItem.PlayCount": "2",
            "Container.CurrentItem": "1",
            "Container.NumItems": "3",
        }
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Add-ons, Old Plugin, Broken, Watched, 1 of 3", True)]


def test_parent_folder_announced_even_when_label_empty():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "Add-on browser",
            "ListItem.Label": "",
            "Container.CurrentItem": "1",
            "Container.NumItems": "6",
        },
        vis={"ListItem.IsParentFolder": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Add-on browser, Parent folder, 1 of 6", True)]


def test_addon_info_dialog_reads_metadata_and_action_buttons():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "Add-on browser",
            "ListItem.Label": "Cool Addon",
            "ListItem.AddonName": "Cool Addon",
            "ListItem.AddonVersion": "2.0.0",
            "ListItem.AddonCreator": "Jane",
            "ListItem.AddonSummary": "Handy tool.",
            "System.CurrentControl": "Install",
            "System.CurrentControlID": "6",
        },
        vis={"Window.IsActive(addoninformation)": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Cool Addon, version 2.0.0, by Jane, Handy tool., Install", True)]

    # Moving to Configure / Uninstall reads the button, NOT the addon name!
    kodi.info["System.CurrentControl"] = "Configure"
    kodi.info["System.CurrentControlID"] = "9"
    reader.poll()
    assert spoken[-1] == ("Configure", True)


def test_filebrowser_folder_hint_and_empty_list():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "File browser",
            "Control.GetLabel(411)": "Install from zip file",
            "Control.GetLabel(412)": "/home/user/Downloads",
            "ListItem.Label": "Downloads",
            "Container.CurrentItem": "2",
            "Container.NumItems": "5",
        },
        vis={"Window.IsActive(filebrowser)": True, "ListItem.IsFolder": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Install from zip file, /home/user/Downloads, Downloads, folder, 2 of 5", True)]

    empty_kodi = FakeKodi(
        info={
            "System.CurrentWindow": "My Videos",
            "Container.NumItems": "0",
        }
    )
    empty_spoken = []
    empty_reader = KodiReader(
        empty_kodi, lambda t, interrupt=True: empty_spoken.append((t, interrupt)), ReaderSettings()
    )
    empty_reader.poll()
    assert empty_spoken == [("My Videos, Empty", True)]


def test_filebrowser_buttons_and_sideblade_focus_override_stale_item():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "File browser",
            "Control.GetLabel(411)": "Install from zip file",
            "Control.GetLabel(412)": "/home/user/Downloads",
            "ListItem.Label": "Downloads",
            "Container.CurrentItem": "2",
            "Container.NumItems": "5",
            "System.CurrentControl": "Downloads",
            "System.CurrentControlID": "450",
        },
        vis={"Window.IsActive(filebrowser)": True, "ListItem.IsFolder": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken[-1] == ("Install from zip file, /home/user/Downloads, Downloads, folder, 2 of 5", True)

    # Moving focus to OK/Cancel button in grouplist 9000 leaves ListItem.Label stale
    kodi.vis["ControlGroup(9000).HasFocus(0)"] = True
    kodi.info["System.CurrentControl"] = "Cancel"
    kodi.info["System.CurrentControlID"] = "414"
    reader.poll()
    assert spoken[-1] == ("Cancel", True)

    # Same generalized fix on normal lists when moving to a sideblade button
    kodi2 = FakeKodi(
        info={
            "System.CurrentWindow": "Videos",
            "ListItem.Label": "Avatar",
            "Container.CurrentItem": "1",
            "Container.NumItems": "10",
            "System.CurrentControl": "Avatar",
            "System.CurrentControlID": "50",
        }
    )
    spoken2 = []
    reader2 = KodiReader(kodi2, lambda t, interrupt=True: spoken2.append((t, interrupt)), ReaderSettings())
    reader2.poll()
    kodi2.info["System.CurrentControl"] = "Sort by"
    kodi2.info["System.CurrentControlID"] = "3"
    reader2.poll()
    assert spoken2[-1] == ("Sort by", True)


def test_extended_progress_and_busy_delay():
    now = [20.0]
    kodi = FakeKodi(
        info={
            "Control.GetLabel(30)": "Installing add-on",
            "Control.GetLabel(31)": "Extracting",
            "System.Progressbar": "50%",
        },
        vis={"Window.IsActive(extendedprogressdialog)": True, "Window.IsActive(busydialog)": True},
    )
    spoken = []
    reader = KodiReader(
        kodi,
        lambda t, interrupt=True: spoken.append((t, interrupt)),
        ReaderSettings(progress_interval_sec=4),
        clock=lambda: now[0],
    )
    reader.poll()
    assert spoken == [("Installing add-on, Extracting, 50 percent", False)]

    now[0] = 21.0
    reader.poll()
    assert spoken[-1] == ("Working", False)


def test_weather_and_path_and_time_announcements():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "Weather",
            "Weather.Location": "Mumbai",
            "Weather.Conditions": "Clear",
            "Weather.Temperature": "28 C",
            "Container.FolderPath": "addons://user/",
            "Container.CurrentItem": "2",
            "Container.NumItems": "9",
        },
        vis={"Window.IsActive(weather)": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken[-1] == ("Weather, Mumbai, Clear, 28 C", True)

    reader.announce_path()
    assert spoken[-1] == ("Weather, Installed add-ons, 2 of 9", True)

    reader.announce_time_date()
    assert len(spoken[-1][0]) > 5 and spoken[-1][1] is True


def test_disabled_reader_emits_nothing():
    kodi = FakeKodi(info={"System.CurrentWindow": "Home", "ListItem.Label": "Movies"})
    spoken = []
    reader = KodiReader(
        kodi,
        lambda t, interrupt=True: spoken.append((t, interrupt)),
        ReaderSettings(enabled=False),
    )
    reader.poll()
    assert spoken == []


def test_extended_progress_dialog_uses_estuary_ids():
    now = [10.0]
    kodi = FakeKodi(
        info={
            "Control.GetLabel(30)": "Installing add-on",
            "Control.GetLabel(31)": "Kodi Screen Reader",
            "Control.GetLabel(32)": "45",
        },
        vis={"Window.IsActive(extendedprogressdialog)": True},
    )
    spoken = []
    reader = KodiReader(
        kodi,
        lambda t, interrupt=True: spoken.append((t, interrupt)),
        ReaderSettings(progress_interval_sec=4),
        clock=lambda: now[0],
    )
    reader.poll()
    assert spoken == [("Installing add-on, Kodi Screen Reader, 45 percent", False)]


def test_addon_settings_reads_heading_not_level_button():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "Add-on settings",
            "Control.GetLabel(20)": "Standard",
            "Control.GetLabel(2)": "Kodi Orca Settings",
            "Control.GetLabel(6)": "Controls speech speed.",
            "System.CurrentControl": "Speech rate",
            "System.CurrentControlID": "101",
            "ListItem.Label": "Stale Addon",
        },
        vis={"Window.IsActive(addonsettings)": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Kodi Orca Settings, Speech rate", True)]
    reader.announce_extra_info()
    assert spoken[-1][0].startswith("Controls speech speed.")


def test_virtual_keyboard_preserves_trailing_space_and_punctuation():
    kodi = FakeKodi(
        info={
            "Control.GetLabel(311)": "Search",
            "Control.GetLabel(312)": "hi",
            "System.CurrentControl": "h",
            "System.CurrentControlID": "10",
        },
        vis={"Window.IsActive(virtualkeyboard)": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    kodi.info["Control.GetLabel(312)"] = "hi "
    reader.poll()
    assert spoken[-1] == ("space", True)
    kodi.info["Control.GetLabel(312)"] = "hi ,"
    reader.poll()
    assert spoken[-1] == (",", True)


def test_pvr_channel_guide_and_rich_playback_status_and_datetime():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "TV channels",
            "ListItem.ChannelNumberLabel": "101",
            "ListItem.ChannelName": "DD National",
            "ListItem.Label": "DD National",
            "ListItem.Title": "Morning News",
            "ListItem.StartTime": "08:00",
            "ListItem.EndTime": "09:00",
            "ListItem.NextTitle": "Krishi Darshan",
            "Container.CurrentItem": "1",
            "Container.NumItems": "20",
            "System.Time": "23:20",
            "System.Date": "30 Dec 2026",
            "Player.Title": "DD National",
            "Player.Time": "00:10",
            "Player.Duration": "01:00",
            "Player.TimeRemaining": "00:50",
            "Player.FinishTime": "00:10",
            "VideoPlayer.AudioLanguage": "Hindi",
            "VideoPlayer.SubtitleLanguage": "English",
        },
        vis={"Player.HasMedia": True, "Player.Playing": True, "VideoPlayer.SubtitlesEnabled": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    all_texts = " | ".join(t for t, _ in spoken)
    assert "Channel 101, DD National, Morning News, 08:00 to 09:00, 1 of 20" in all_texts
    reader.announce_extra_info()
    assert "Next, Krishi Darshan" in spoken[-1][0]
    reader.announce_datetime()
    assert spoken[-1] == ("23:20, 30 Dec 2026", True)
    reader.announce_playback_status()
    assert "00:50 remaining" in spoken[-1][0]
    assert "audio Hindi" in spoken[-1][0]
    assert "subtitles English" in spoken[-1][0]
