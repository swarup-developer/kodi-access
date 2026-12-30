import pathlib
import wave
import zipfile

import pytest

from sounds import SOUND_FILES, SoundPlayer
from updater import (
    apply_zip_update,
    is_newer_version,
    load_update_state,
    parse_version,
    save_update_state,
    should_check_now,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADDON = ROOT / "service.kodi.orca"


def test_parse_and_compare_versions():
    assert parse_version("v1.2.3") == (1, 2, 3)
    assert parse_version("1.2") == (1, 2, 0)
    assert parse_version("invalid") is None
    assert is_newer_version("v1.3.0", "1.2.0") is True
    assert is_newer_version("1.2.0", "1.2.0") is False
    assert is_newer_version("1.1.9", "1.2.0") is False


def test_bundled_cc0_sounds_and_icon_valid():
    player = SoundPlayer(str(ADDON), enabled=True)
    for cue in SOUND_FILES:
        path = player.path_for(cue)
        assert path is not None, f"Missing sound for cue {cue}"
        with wave.open(path, "rb") as wf:
            assert wf.getnframes() > 100
            assert wf.getframerate() == 44100
    assert (ADDON / "icon.png").is_file()


def test_apply_zip_update_replaces_atomically(tmp_path):
    target = tmp_path / "service.kodi.orca"
    target.mkdir()
    (target / "addon.xml").write_text(
        '<addon id="service.kodi.orca" version="1.0.0"></addon>', encoding="utf-8"
    )
    (target / "old_file.txt").write_text("old", encoding="utf-8")

    zip_path = tmp_path / "service.kodi.orca-1.5.0.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            "service.kodi.orca/addon.xml",
            '<addon id="service.kodi.orca" version="1.5.0"></addon>',
        )
        zf.writestr(
            "service.kodi.orca/resources/lib/hello.py",
            "VALUE = 42\n",
        )

    new_ver = apply_zip_update(str(zip_path), str(target))
    assert new_ver == "1.5.0"
    assert not (target / "old_file.txt").exists()
    assert (target / "resources" / "lib" / "hello.py").is_file()


def test_apply_zip_update_rejects_path_traversal(tmp_path):
    target = tmp_path / "service.kodi.orca"
    target.mkdir()
    zip_path = tmp_path / "bad.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("../escape.txt", "boom")

    with pytest.raises(ValueError, match="Unsafe archive path"):
        apply_zip_update(str(zip_path), str(target))


def test_update_state_caching_and_interval(tmp_path):
    state_file = tmp_path / "update_state.json"
    assert should_check_now(str(state_file), interval_hours=6, now=1000.0) is True
    save_update_state(str(state_file), {"last_check": 1000.0, "etag": '"abc"'})
    assert load_update_state(str(state_file))["etag"] == '"abc"'
    assert should_check_now(str(state_file), interval_hours=6, now=1000.0 + 60.0) is False
    assert should_check_now(str(state_file), interval_hours=6, now=1000.0 + 6 * 3600.0) is True


def test_apply_zip_update_rejects_wrong_addon_id(tmp_path):
    target = tmp_path / "service.kodi.orca"
    target.mkdir()
    zip_path = tmp_path / "wrong.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("other.addon/addon.xml", '<addon id="other.addon" version="2.0.0"></addon>')

    with pytest.raises(ValueError, match="Unexpected add-on ID"):
        apply_zip_update(str(zip_path), str(target))
