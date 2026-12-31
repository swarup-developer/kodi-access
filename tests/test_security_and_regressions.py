import io
import json
import pathlib
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

import pytest

ADDON_LIB = pathlib.Path(__file__).resolve().parent.parent / "service.kodi.orca" / "resources" / "lib"
if str(ADDON_LIB) not in sys.path:
    sys.path.insert(0, str(ADDON_LIB))

from audio_description import AudioDescriptionPreferer
from backup_restore import export_backup, import_backup
from diagnostics import build_diagnostics_text, save_diagnostics_report
from stream_health import _SafeStreamRedirectHandler, is_safe_stream_url
from subtitle_reader import _player_time_to_sec, find_external_subtitle
from updater import fetch_latest_release
from window_focus import _WM_CLASS_KODI_RE


def test_stream_health_blocks_ssrf_redirects():
    handler = _SafeStreamRedirectHandler()
    req = urllib.request.Request("https://example.com/stream.m3u8")

    # Redirect to loopback or cloud metadata must raise URLError
    for bad_target in (
        "http://127.0.0.1:8080/admin",
        "http://localhost/secret",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "http://[::1]/",
    ):
        with pytest.raises(urllib.error.URLError):
            handler.redirect_request(req, None, 302, "Found", {}, bad_target)

    # Safe redirect target is allowed
    assert is_safe_stream_url("https://cdn.example.com/live.m3u8")


def test_diagnostics_redacts_bearer_url_creds_and_query_params_and_blocks_symlink(tmp_path):
    log_file = tmp_path / "kodi.log"
    log_file.write_text(
        "INFO: service.kodi.orca Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc.def\n"
        "DEBUG: pvr.iptvsimple fetching http://alice:hunter2@iptv.example.com/live?auth=XYZ99&pwd=PW123&ok=1\n",
        encoding="utf-8",
    )
    report = build_diagnostics_text(
        version="3.0.0",
        backend="Linda",
        settings_summary={},
        kodi_log_path=str(log_file),
    )
    assert "eyJhbGciOiJIUzI1NiJ9" not in report
    assert "hunter2" not in report
    assert "XYZ99" not in report
    assert "PW123" not in report
    assert "Bearer [REDACTED]" in report
    assert "alice:[REDACTED]@iptv.example.com" in report
    assert "auth=[REDACTED]" in report
    assert "pwd=[REDACTED]" in report

    # Writing to a symlink must be refused
    real_file = tmp_path / "real.txt"
    real_file.write_text("keep", encoding="utf-8")
    link = tmp_path / "diag_link.txt"
    link.symlink_to(real_file)
    with pytest.raises(ValueError):
        save_diagnostics_report(str(link), "overwrite?")
    assert real_file.read_text(encoding="utf-8") == "keep"


def test_backup_restore_rejects_symlinks_and_bool_schema(tmp_path):
    profile = tmp_path / "profile"
    profile.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text('{"leak": true}', encoding="utf-8")

    # Symlink destination refused on export
    bad_dest = tmp_path / "export_link.json"
    bad_dest.symlink_to(secret)
    with pytest.raises(ValueError):
        export_backup(str(profile), str(bad_dest))

    # Symlink source refused on import
    with pytest.raises(ValueError):
        import_backup(str(bad_dest), str(profile))

    # Boolean schema_version refused (bool is subclass of int in Python)
    bool_bak = tmp_path / "bool.json"
    bool_bak.write_text(
        json.dumps({"schema_version": True, "addon_id": "service.kodi.orca", "files": {}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        import_backup(str(bool_bak), str(profile))

    # Zero/negative schema_version refused
    zero_bak = tmp_path / "zero.json"
    zero_bak.write_text(
        json.dumps({"schema_version": 0, "addon_id": "service.kodi.orca", "files": {}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        import_backup(str(zero_bak), str(profile))

    # Symlink target inside profile dir refused on restore
    (profile / "channels.json").symlink_to(secret)
    good_bak = tmp_path / "good.json"
    good_bak.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "addon_id": "service.kodi.orca",
                "files": {"channels.json": {"favorites": []}},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        import_backup(str(good_bak), str(profile))


def test_subtitle_reader_blocks_symlink_and_handles_bad_time(tmp_path):
    media = tmp_path / "movie.mkv"
    media.write_bytes(b"fake")
    secret = tmp_path / "secret.txt"
    secret.write_text("1\n00:00:00,000 --> 00:00:05,000\nTOP SECRET\n", encoding="utf-8")
    (tmp_path / "movie.srt").symlink_to(secret)
    assert find_external_subtitle(str(media)) is None

    assert _player_time_to_sec({"hours": "bad", "minutes": 1}) is None
    assert _player_time_to_sec({"hours": 0, "minutes": 1, "seconds": 30, "milliseconds": 500}) == 90.5


def test_window_focus_wm_class_rejects_substring_false_positive():
    assert _WM_CLASS_KODI_RE.search('WM_CLASS(STRING) = "Kodi", "Kodi"')
    assert _WM_CLASS_KODI_RE.search('WM_CLASS(STRING) = "kodi.bin", "Kodi"')
    assert not _WM_CLASS_KODI_RE.search('WM_CLASS(STRING) = "kodi-notes", "Code"')
    assert not _WM_CLASS_KODI_RE.search('WM_CLASS(STRING) = "google-chrome", "Google-chrome"')


def test_audio_description_handles_non_list_streams():
    def _exec(cmd: str) -> str:
        method = json.loads(cmd)["method"]
        if method == "Player.GetItem":
            return json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"item": {"file": "/a.mkv"}}})
        return json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"audiostreams": {"bad": 1}}})

    p = AudioDescriptionPreferer(lambda *a, **kw: None, enabled=True, executor=_exec)
    assert p.check_and_select() is False


def test_updater_ignores_skin_zip_in_fallback(monkeypatch):
    payload = json.dumps(
        {
            "tag_name": "v9.0.0",
            "draft": False,
            "prerelease": False,
            "body": "Test release",
            "assets": [
                {
                    "name": "skin.kodiaccess-9.0.0.zip",
                    "browser_download_url": "https://github.com/swarup-developer/kodi-access/releases/download/v9.0.0/skin.kodiaccess-9.0.0.zip",
                }
            ],
        }
    ).encode("utf-8")

    class _FakeResp(io.BytesIO):
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    class _FakeOpener:
        def open(self, req, timeout=8.0):
            return _FakeResp(payload)

    monkeypatch.setattr("updater._build_opener", lambda: _FakeOpener())
    assert fetch_latest_release("3.0.0") is None


def test_skin_pvr_guide_uses_epggrid_and_addon_info_dynamic_labels():
    root = pathlib.Path(__file__).resolve().parent.parent
    guide = ET.parse(root / "skin.kodiaccess" / "xml" / "MyPVRGuide.xml").getroot()
    assert guide.find(".//control[@type='epggrid'][@id='50']") is not None

    info = ET.parse(root / "skin.kodiaccess" / "xml" / "DialogAddonInfo.xml").getroot()
    for bid in ("6", "7"):
        btn = info.find(f".//control[@type='button'][@id='{bid}']")
        assert btn is not None
        lbl = btn.find("label")
        assert lbl is not None and not (lbl.text or "").strip()
