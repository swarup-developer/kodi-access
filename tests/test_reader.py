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
            "System.CurrentControl": "Yes",
            "System.CurrentControlID": "11",
        },
        vis={"Window.IsActive(yesnodialog)": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Confirm uninstall, Remove this add-on?, YesNo, Yes", True)]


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
    assert spoken == [("Context menu, ContextMenu, Play from here", True)]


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
    assert spoken == [("Cool Addon, version 2.0.0, by Jane, Handy tool., Add-on browser, Install", True)]

    # Moving to Configure / Uninstall reads the button, NOT the addon name!
    kodi.info["System.CurrentControl"] = "Configure"
    kodi.info["System.CurrentControlID"] = "9"
    reader.poll()
    assert spoken[-1] == ("Configure", True)


def test_filebrowser_folder_hint_and_empty_list():
    kodi = FakeKodi(
        info={
            "System.CurrentWindow": "File browser",
            "Control.GetLabel(412)": "Install from zip file",
            "ListItem.Label": "Downloads",
            "Container.CurrentItem": "2",
            "Container.NumItems": "5",
        },
        vis={"Window.IsActive(filebrowser)": True, "ListItem.IsFolder": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Install from zip file, File browser, Downloads, folder, 2 of 5", True)]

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
