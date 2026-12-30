from reader import KodiReader
from settings import ReaderSettings


class FakeKodi:
    def __init__(self, info=None, vis=None):
        self.info = dict(info or {})
        self.vis = dict(vis or {})

    def get_info_label(self, label: str) -> str:
        return self.info.get(label, "")

    def get_cond_visibility(self, cond: str) -> bool:
        return bool(self.vis.get(cond, False))


def test_window_and_focus_deduplication():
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
    reader.poll()  # duplicate tick should not re-speak
    assert spoken == [("Home, Movies, 1 of 8", True)]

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


def test_notification_is_non_interrupting():
    kodi = FakeKodi(
        info={
            "Control.GetLabel(401)": "Add-on updated",
            "Control.GetLabel(402)": "Installed v1.0.0",
        },
        vis={"Window.IsActive(notification)": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    reader.poll()
    assert spoken == [("Notification, Add-on updated, Installed v1.0.0", False)]


def test_virtual_keyboard_echoes_and_masks_passwords():
    kodi = FakeKodi(
        info={
            "Control.GetLabel(311)": "Enter search",
            "Control.GetLabel(312)": "a",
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


def test_playback_and_extra_info():
    kodi = FakeKodi(
        info={
            "Player.Title": "Big Buck Bunny",
            "Player.Time": "01:10",
            "Player.Duration": "09:56",
            "ListItem.Label": "Big Buck Bunny",
            "ListItem.Year": "2008",
            "ListItem.Plot": "A giant rabbit.",
        },
        vis={"Player.HasMedia": True, "Player.Playing": True},
    )
    spoken = []
    reader = KodiReader(kodi, lambda t, interrupt=True: spoken.append((t, interrupt)), ReaderSettings())
    reader.poll()
    assert spoken == [("Playing, Big Buck Bunny", False)]

    reader.announce_playback_status()
    assert spoken[-1] == ("Playing, Big Buck Bunny, 01:10 of 09:56", True)

    reader.announce_extra_info()
    assert spoken[-1] == ("Big Buck Bunny, 2008, A giant rabbit.", True)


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
