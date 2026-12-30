"""Kodi label cleaning and speech text formatting utilities."""

from __future__ import annotations

import re

_COLOR_TAG_RE = re.compile(r"\[/?COLOR[^\]]*\]", re.IGNORECASE)
_STYLE_TAG_RE = re.compile(
    r"\[/?(?:B|I|LIGHT|UPPERCASE|LOWERCASE|CAPITALIZE|TAB|INDENT)\]",
    re.IGNORECASE,
)
_CR_RE = re.compile(r"\[CR\]", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")
_SEPARATOR_RE = re.compile(r"\s*[|•·]+\s*")


def clean_kodi_text(text: str | None) -> str:
    """Strip Kodi formatting tags and collapse whitespace into natural speech text."""
    if not text:
        return ""
    value = _CR_RE.sub(", ", text)
    value = _COLOR_TAG_RE.sub("", value)
    value = _STYLE_TAG_RE.sub("", value)
    value = _SEPARATOR_RE.sub(", ", value)
    value = _WHITESPACE_RE.sub(" ", value).strip()
    # Trim stray leading/trailing punctuation left behind by stripped tags
    value = value.strip(",;:")
    return value.strip()


def join_parts(*parts: str | None, sep: str = ", ") -> str:
    """Join non-empty cleaned text parts while avoiding exact adjacent duplicates."""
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
