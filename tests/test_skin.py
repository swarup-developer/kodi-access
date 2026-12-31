import pathlib
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIN = ROOT / "skin.kodiaccess"
ADDON = ROOT / "service.kodi.orca"


def test_skin_addon_xml_and_version_match():
    skin_root = ET.parse(SKIN / "addon.xml").getroot()
    addon_root = ET.parse(ADDON / "addon.xml").getroot()
    assert skin_root.attrib["id"] == "skin.kodiaccess"
    assert skin_root.attrib["version"] == addon_root.attrib["version"]
    gui_imp = skin_root.find("./requires/import[@addon='xbmc.gui']")
    assert gui_imp is not None
    assert gui_imp.attrib["version"] == "5.17.0"


def test_skin_all_xml_valid_and_zero_animations():
    xml_files = sorted(SKIN.rglob("*.xml"))
    assert len(xml_files) >= 50
    for path in xml_files:
        root = ET.parse(path).getroot()
        assert root.find(".//animation") is None, f"Unexpected <animation> in {path.name}"
        assert root.find(".//fadetime") is None, f"Unexpected <fadetime> in {path.name}"
        for st in root.findall(".//scrolltime"):
            assert (st.text or "").strip() == "0", f"Non-zero scrolltime in {path.name}"


def test_skin_osd_buttons_have_spoken_labels():
    for fname in ("VideoOSD.xml", "MusicOSD.xml"):
        root = ET.parse(SKIN / "xml" / fname).getroot()
        buttons = root.findall(".//control[@type='button']")
        assert buttons, f"No buttons in {fname}"
        for btn in buttons:
            lbl = btn.find("label")
            assert lbl is not None and (lbl.text or "").strip(), (
                f"Unlabeled button id={btn.attrib.get('id')} in {fname}"
            )


def test_skin_assets_exist_and_lightweight():
    assert (SKIN / "media" / "colors" / "white.png").is_file()
    assert (SKIN / "media" / "colors" / "black.png").is_file()
    assert (SKIN / "resources" / "icon.png").is_file()
    total_bytes = sum(p.stat().st_size for p in SKIN.rglob("*") if p.is_file())
    assert total_bytes < 200_000, f"Skin too large: {total_bytes} bytes"


def test_skin_covers_all_core_kodi_windows():
    required = {
        "Home.xml",
        "Startup.xml",
        "Pointer.xml",
        "Font.xml",
        "Defaults.xml",
        "Includes.xml",
        "AddonBrowser.xml",
        "DialogAddonInfo.xml",
        "DialogAddonSettings.xml",
        "DialogBusy.xml",
        "DialogButtonMenu.xml",
        "DialogConfirm.xml",
        "DialogContextMenu.xml",
        "DialogExtendedProgressBar.xml",
        "DialogKeyboard.xml",
        "DialogNotification.xml",
        "DialogNumeric.xml",
        "DialogSeekBar.xml",
        "DialogSelect.xml",
        "DialogSettings.xml",
        "DialogSlider.xml",
        "DialogTextViewer.xml",
        "DialogVolumeBar.xml",
        "FileBrowser.xml",
        "FileManager.xml",
        "LoginScreen.xml",
        "MusicOSD.xml",
        "MusicVisualisation.xml",
        "MyMusicNav.xml",
        "MyPVRChannels.xml",
        "MyPVRGuide.xml",
        "MyVideoNav.xml",
        "MyWeather.xml",
        "Settings.xml",
        "SettingsCategory.xml",
        "SettingsSystemInfo.xml",
        "VideoFullScreen.xml",
        "VideoOSD.xml",
    }
    present = {p.name for p in (SKIN / "xml").glob("*.xml")}
    missing = required - present
    assert not missing, f"Missing required skin XMLs: {sorted(missing)}"

    timers_root = ET.parse(SKIN / "xml" / "Timers.xml").getroot()
    assert timers_root.tag == "timers"
