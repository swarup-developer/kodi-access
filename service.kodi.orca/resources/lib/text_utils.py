"""Kodi label cleaning, path formatting, and speech text utilities."""

from __future__ import annotations

import re

_COLOR_TAG_RE = re.compile(r"\[/?COLOR[^\]]*\]", re.IGNORECASE)
_STYLE_TAG_RE = re.compile(
    r"\[/?(?:B|I|LIGHT|UPPERCASE|LOWERCASE|CAPITALIZE|TAB|INDENT)\]",
    re.IGNORECASE,
)
_CR_RE = re.compile(r"\[CR\]", re.IGNORECASE)
_CHECKED_RE = re.compile(r"\((?:\*|•|x|X)\)|\[(?:x|X)\]|[☑✓]")
_UNCHECKED_RE = re.compile(r"\(\s\)|\[\s\]|☐")
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_WHITESPACE_RE = re.compile(r"\s+")
_SEPARATOR_RE = re.compile(r"\s*[|•·]+\s*")

_SMART_TRANS = str.maketrans(
    {
        "\xa0": " ",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2026": "...",
    }
)

_ADDON_PATH_NAMES: tuple[tuple[str, str], ...] = (
    ("addons://user/", "Installed add-ons"),
    ("addons://all/", "All add-ons"),
    ("addons://sources/video/", "Video add-ons"),
    ("addons://sources/audio/", "Music add-ons"),
    ("addons://sources/image/", "Picture add-ons"),
    ("addons://sources/executable/", "Program add-ons"),
    ("addons://sources/game/", "Game add-ons"),
    ("addons://repos/", "Repositories"),
    ("addons://install/", "Install from repository"),
    ("addons://recently_updated/", "Recently updated add-ons"),
    ("addons://outdated/", "Available updates"),
    ("addons://disabled/", "Disabled add-ons"),
    ("addons://search/", "Add-on search"),
    ("addons://", "Add-ons"),
)


def strip_kodi_markup(text: str | None) -> str:
    """Strip Kodi formatting tags while preserving exact characters and trailing spaces."""
    if not text:
        return ""
    value = _COLOR_TAG_RE.sub("", text)
    value = _STYLE_TAG_RE.sub("", value)
    return value


def clean_kodi_text(text: str | None) -> str:
    """Strip Kodi formatting tags, normalize unicode, and collapse whitespace."""
    if not text:
        return ""
    value = text.translate(_SMART_TRANS)
    value = _ZERO_WIDTH_RE.sub("", value)
    value = _CR_RE.sub(", ", value)
    value = _COLOR_TAG_RE.sub("", value)
    value = _STYLE_TAG_RE.sub("", value)
    value = _CHECKED_RE.sub(" checked ", value)
    value = _UNCHECKED_RE.sub(" unchecked ", value)
    value = _SEPARATOR_RE.sub(", ", value)
    value = _WHITESPACE_RE.sub(" ", value).strip()
    value = value.strip(",;:")
    return value.strip()


def join_parts(*parts: str | None, sep: str = ", ") -> str:
    """Join non-empty cleaned text parts while avoiding exact duplicates."""
    result: list[str] = []
    seen_lower: set[str] = set()
    for raw in parts:
        cleaned = clean_kodi_text(raw)
        if not cleaned:
            continue
        key = cleaned.lower()
        if key in seen_lower:
            continue
        seen_lower.add(key)
        result.append(cleaned)
    return sep.join(result)


def format_list_position(current: str | None, total: str | None) -> str:
    """Format Kodi Container.CurrentItem / Container.NumItems as 'X of Y'."""
    cur = clean_kodi_text(current)
    tot = clean_kodi_text(total)
    if not cur.isdigit() or not tot.isdigit():
        return ""
    cur_i = int(cur)
    tot_i = int(tot)
    if tot_i <= 0 or cur_i <= 0:
        return ""
    return f"{cur_i} of {tot_i}"


def format_progress(percent_raw: str | None) -> int | None:
    """Parse Kodi System.Progressbar into an integer percentage 0..100."""
    cleaned = clean_kodi_text(percent_raw).rstrip("%").strip()
    if not cleaned:
        return None
    try:
        value = int(float(cleaned))
    except ValueError:
        return None
    return max(0, min(100, value))


def format_friendly_label(label: str | None) -> str:
    """Convert special Kodi navigation labels like '..' into spoken descriptions."""
    cleaned = clean_kodi_text(label)
    if cleaned == "..":
        return "Parent folder"
    return cleaned


def format_friendly_path(path: str | None) -> str:
    """Turn raw Kodi virtual URIs like 'addons://user/' into readable names."""
    if not path:
        return ""
    raw = path.strip()
    low = raw.lower()
    for prefix, friendly in _ADDON_PATH_NAMES:
        if low == prefix or low == prefix.rstrip("/"):
            return friendly
        if low.startswith(prefix) and prefix != "addons://":
            tail = raw[len(prefix):].strip("/").replace(".", " ").replace("_", " ")
            return join_parts(friendly, tail)
    if low.startswith("special://home"):
        return "Kodi home folder"
    if low.startswith("special://"):
        return raw.split("://", 1)[1].strip("/").replace("/", ", ")
    if low.startswith("plugin://"):
        return raw.split("://", 1)[1].strip("/").replace(".", " ")
    # Regular filesystem path: speak the last 2 components concisely
    if "/" in raw:
        segs = [s for s in raw.split("/") if s]
        return ", ".join(segs[-2:]) if segs else "Root"
    return clean_kodi_text(raw)


def format_episode_tag(season: str | None, episode: str | None) -> str:
    """Format TV show season and episode numbers concisely."""
    s = clean_kodi_text(season)
    e = clean_kodi_text(episode)
    parts: list[str] = []
    if s.isdigit() and int(s) > 0:
        parts.append(f"Season {int(s)}")
    if e.isdigit() and int(e) > 0:
        parts.append(f"Episode {int(e)}")
    return ", ".join(parts)


def describe_keyboard_edit(prev_text: str, new_text: str) -> str:
    """Describe edits in Kodi's virtual keyboard concisely."""
    if new_text == prev_text:
        return ""
    if not new_text:
        return "Cleared"
    if prev_text and new_text.startswith(prev_text) and len(new_text) == len(prev_text) + 1:
        ch = new_text[-1]
        if ch == " ":
            return "space"
        return ch
    if prev_text and prev_text.startswith(new_text) and len(prev_text) == len(new_text) + 1:
        deleted = prev_text[-1]
        if deleted == " ":
            return "deleted space"
        return f"deleted {deleted}"
    return new_text


def looks_masked(text: str) -> bool:
    """Return True if a virtual keyboard value looks like a masked password."""
    stripped = text.strip()
    if len(stripped) < 2:
        return False
    return set(stripped) <= {"*", "•"}
