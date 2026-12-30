from text_utils import (
    clean_kodi_text,
    describe_keyboard_edit,
    format_episode_tag,
    format_friendly_label,
    format_friendly_path,
    format_list_position,
    format_progress,
    join_parts,
    looks_masked,
    strip_kodi_markup,
)


def test_strip_kodi_markup_preserves_trailing_space_and_punctuation():
    assert strip_kodi_markup("[B][COLOR red]hello [/COLOR][/B]") == "hello "
    assert strip_kodi_markup("a,") == "a,"
    assert strip_kodi_markup("a:") == "a:"


def test_clean_kodi_text_normalizes_unicode_and_symbols():
    assert clean_kodi_text("“Hello”\xa0\u200b☑") == '"Hello" checked'
    assert clean_kodi_text("Option ☐") == "Option unchecked"


def test_format_friendly_path():
    assert format_friendly_path("addons://user/") == "Installed add-ons"
    assert format_friendly_path("addons://all/") == "All add-ons"
    assert format_friendly_path("addons://sources/video/") == "Video add-ons"
    assert format_friendly_path("special://home") == "Kodi home folder"
    assert format_friendly_path("/home/user/Downloads/addons") == "Downloads, addons"


def test_clean_kodi_text_strips_bbcode_and_separators():
    raw = "[B][COLOR yellow]Movies[/COLOR][/B][CR]Action | Drama • 2026"
    assert clean_kodi_text(raw) == "Movies, Action, Drama, 2026"


def test_clean_kodi_text_normalizes_checkboxes_and_radios():
    assert clean_kodi_text("Subtitles (•)") == "Subtitles checked"
    assert clean_kodi_text("Subtitles (*)") == "Subtitles checked"
    assert clean_kodi_text("Subtitles [X]") == "Subtitles checked"
    assert clean_kodi_text("Subtitles ( )") == "Subtitles unchecked"
    assert clean_kodi_text("Subtitles [ ]") == "Subtitles unchecked"


def test_format_episode_tag():
    assert format_episode_tag("1", "3") == "Season 1, Episode 3"
    assert format_episode_tag("0", "5") == "Episode 5"
    assert format_episode_tag("", "") == ""


def test_clean_kodi_text_handles_empty_and_punctuation():
    assert clean_kodi_text(None) == ""
    assert clean_kodi_text("  [B][/B] ; ") == ""


def test_join_parts_deduplicates_case_insensitive():
    assert join_parts("Movies", "movies", "3 of 12", None, "") == "Movies, 3 of 12"


def test_format_list_position():
    assert format_list_position("3", "12") == "3 of 12"
    assert format_list_position("0", "12") == ""
    assert format_list_position("x", "12") == ""
    assert format_list_position("2", "0") == ""


def test_format_progress():
    assert format_progress("42%") == 42
    assert format_progress("99.4") == 99
    assert format_progress("150") == 100
    assert format_progress("-5") == 0
    assert format_progress("") is None
    assert format_progress("abc") is None


def test_format_friendly_label():
    assert format_friendly_label("..") == "Parent folder"
    assert format_friendly_label("  Settings ") == "Settings"


def test_describe_keyboard_edit():
    assert describe_keyboard_edit("ab", "abc") == "c"
    assert describe_keyboard_edit("ab", "ab ") == "space"
    assert describe_keyboard_edit("abc", "ab") == "deleted c"
    assert describe_keyboard_edit("ab ", "ab") == "deleted space"
    assert describe_keyboard_edit("abc", "") == "Cleared"
    assert describe_keyboard_edit("", "hello") == "hello"
    assert describe_keyboard_edit("abc", "abc") == ""


def test_looks_masked():
    assert looks_masked("****") is True
    assert looks_masked("•••") is True
    assert looks_masked("a") is False
    assert looks_masked("secret") is False
