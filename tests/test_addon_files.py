import pathlib
import xml.etree.ElementTree as ET

from keymap_manager import KEYMAP_FILENAME, install_keymap, remove_keymap

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADDON = ROOT / "service.kodi.orca"


def test_addon_xml_valid():
    tree = ET.parse(ADDON / "addon.xml")
    root = tree.getroot()
    assert root.attrib["id"] == "service.kodi.orca"
    svc = root.find("extension[@point='xbmc.service']")
    assert svc is not None
    assert (ADDON / svc.attrib["library"]).is_file()


def test_settings_xml_and_strings_po_match():
    tree = ET.parse(ADDON / "resources" / "settings.xml")
    po_text = (
        ADDON / "resources" / "language" / "resource.language.en_gb" / "strings.po"
    ).read_text(encoding="utf-8")

    label_ids = set()
    for elem in tree.iter():
        lbl = elem.attrib.get("label")
        if lbl and lbl.isdigit():
            label_ids.add(lbl)
    assert label_ids
    for lid in sorted(label_ids):
        assert f'msgctxt "#{lid}"' in po_text, f"Missing string #{lid} in strings.po"


def test_keymap_xml_valid():
    keymap = ADDON / "resources" / "keymap" / KEYMAP_FILENAME
    tree = ET.parse(keymap)
    actions = [el.text for el in tree.iter() if el.text and "NotifyAll(" in el.text]
    assert any("TOGGLE_ON_OFF" in a for a in actions)
    assert any("REPEAT" in a for a in actions)
    assert any("EXTRA" in a for a in actions)
    assert any("SETTINGS" in a for a in actions)
    assert any("BACKEND" in a for a in actions)
    assert any("DATETIME" in a for a in actions)
    assert any("RATE_UP" in a for a in actions)
    assert any("RATE_DOWN" in a for a in actions)


def test_keymap_install_and_remove(tmp_path):
    target_dir = tmp_path / "keymaps"
    assert install_keymap(str(ADDON), str(target_dir)) is True
    assert (target_dir / KEYMAP_FILENAME).is_file()
    # Second call is a no-op
    assert install_keymap(str(ADDON), str(target_dir)) is False
    assert remove_keymap(str(target_dir)) is True
    assert not (target_dir / KEYMAP_FILENAME).exists()
