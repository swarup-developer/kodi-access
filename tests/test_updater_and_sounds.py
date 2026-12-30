import hashlib
import pathlib
import stat
import wave
import zipfile

import pytest

from sounds import SOUND_FILES, SoundPlayer
from updater import (
    UpdateInfo,
    _validate_github_https_url,
    _validate_repo,
    _verify_sha256,
    apply_zip_update,
    download_and_install_update,
    format_whats_new,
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


def test_security_rejects_symlinks_in_zip(tmp_path):
    target = tmp_path / "service.kodi.orca"
    target.mkdir()
    zip_path = tmp_path / "symlink.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zi = zipfile.ZipInfo("service.kodi.orca/evil_link")
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(zi, "/etc/passwd")

    with pytest.raises(ValueError, match="Unsafe archive entry type"):
        apply_zip_update(str(zip_path), str(target))


def test_security_rejects_backslash_traversal_and_dtd(tmp_path):
    target = tmp_path / "service.kodi.orca"
    target.mkdir()

    bad_zip = tmp_path / "backslash.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("service.kodi.orca\\..\\..\\evil.txt", "boom")
    with pytest.raises(ValueError, match="Unsafe archive path"):
        apply_zip_update(str(bad_zip), str(target))

    dtd_zip = tmp_path / "dtd.zip"
    with zipfile.ZipFile(dtd_zip, "w") as zf:
        zf.writestr(
            "service.kodi.orca/addon.xml",
            '<!DOCTYPE foo [<!ENTITY xxe "boom">]><addon id="service.kodi.orca" version="9.9.9"></addon>',
        )
    with pytest.raises(ValueError, match="DTD/ENTITY"):
        apply_zip_update(str(dtd_zip), str(target))


def test_security_url_repo_sha256_and_downgrade_checks(tmp_path):
    assert _validate_repo("swarup-developer/kodi-orca-reader") == "swarup-developer/kodi-orca-reader"
    with pytest.raises(ValueError):
        _validate_repo("bad/repo/extra")
    with pytest.raises(ValueError):
        _validate_github_https_url("http://github.com/a/b.zip")
    with pytest.raises(ValueError):
        _validate_github_https_url("https://evil.example.com/a.zip")
    assert _validate_github_https_url("https://github.com/swarup-developer/kodi-orca-reader/releases/download/v2.0.0/a.zip")

    # Verify SHA-256 enforcement and downgrade blocking
    target = tmp_path / "service.kodi.orca"
    target.mkdir()
    src_zip = tmp_path / "pkg.zip"
    with zipfile.ZipFile(src_zip, "w") as zf:
        zf.writestr("service.kodi.orca/addon.xml", '<addon id="service.kodi.orca" version="1.0.0"></addon>')
    digest = hashlib.sha256(src_zip.read_bytes()).hexdigest()
    _verify_sha256(str(src_zip), digest)
    with pytest.raises(ValueError, match="SHA-256"):
        _verify_sha256(str(src_zip), "0" * 64)

    info = UpdateInfo(
        version="1.0.0",
        download_url="https://github.com/swarup-developer/kodi-orca-reader/releases/download/v1.0.0/pkg.zip",
        asset_name="../../should_be_ignored.zip",
        sha256=digest,
    )
    with pytest.raises(ValueError, match="downgrade"):
        download_and_install_update(
            info,
            str(target),
            current_version="2.0.0",
            downloader=lambda url, dest, timeout: pathlib.Path(dest).write_bytes(src_zip.read_bytes()),
        )


def test_dynamic_version_and_whats_new_formatting():
    import importlib.util
    import xml.etree.ElementTree as ET

    pkg_init = importlib.util.spec_from_file_location(
        "orca_pkg_init_check", str(ADDON / "resources" / "lib" / "__init__.py")
    )
    mod = importlib.util.module_from_spec(pkg_init)
    pkg_init.loader.exec_module(mod)

    xml_ver = ET.parse(ADDON / "addon.xml").getroot().attrib["version"]
    assert mod.get_version() == xml_ver
    assert mod.__version__ == xml_ver

    raw_notes = "What's New\n- **Faster** startup\n- Fixed `parent folder` reading\n"
    formatted = format_whats_new(raw_notes)
    assert formatted == "Faster startup. Fixed parent folder reading"
    assert len(format_whats_new("word " * 100, max_chars=80)) <= 83

    extract_spec = importlib.util.spec_from_file_location(
        "extract_whats_new_mod", str(ROOT / "tools" / "extract_whats_new.py")
    )
    ext_mod = importlib.util.module_from_spec(extract_spec)
    extract_spec.loader.exec_module(ext_mod)
    assert ext_mod.get_addon_version() == xml_ver
    notes = ext_mod.extract_whats_new(xml_ver)
    assert notes.startswith("What's New\n-")
