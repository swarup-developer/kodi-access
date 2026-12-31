"""Accessible Live TV / PVR Channel Search, Category Filter, Favorites & Recents.

Works purely with the user's own configured Kodi PVR source (e.g., an authorized
M3U/IPTV playlist in ``pvr.iptvsimple``). Never bundles unauthorized stream URLs.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass, field
from typing import Any, Callable

from kodi_rpc import call_jsonrpc

LOGGER = logging.getLogger("kodi_orca.channels")

_ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')
_MAX_STATE_BYTES = 1024 * 1024
_MAX_RECENTS = 30
_MAX_M3U_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class ChannelEntry:
    label: str
    channel_id: int | None = None
    number: str = ""
    categories: tuple[str, ...] = field(default_factory=tuple)
    now_playing: str = ""
    next_up: str = ""
    stream_url: str = ""

    @property
    def key(self) -> str:
        if self.channel_id is not None:
            return f"pvr:{self.channel_id}"
        if self.stream_url:
            return f"url:{self.stream_url}"
        return f"name:{self.label.lower()}"

    def display_label(self, *, is_favorite: bool = False) -> str:
        parts: list[str] = []
        if is_favorite:
            parts.append("Favorite")
        if self.number:
            parts.append(f"{self.number}. {self.label}")
        else:
            parts.append(self.label)
        if self.categories:
            parts.append(f"[{self.categories[0]}]")
        if self.now_playing:
            parts.append(f"Now: {self.now_playing}")
        return " ".join(parts)


def _atomic_write_json(path: str, payload: object) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".ch_", dir=directory)
    try:
        try:
            os.fchmod(fd, 0o600)
        except Exception:
            pass
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def load_channel_state(path: str | None) -> dict[str, list[dict[str, Any]]]:
    if not path or not os.path.isfile(path):
        return {"favorites": [], "recents": []}
    try:
        if os.path.getsize(path) > _MAX_STATE_BYTES:
            return {"favorites": [], "recents": []}
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {"favorites": [], "recents": []}
        favs = data.get("favorites") if isinstance(data.get("favorites"), list) else []
        recs = data.get("recents") if isinstance(data.get("recents"), list) else []
        return {"favorites": favs, "recents": recs}
    except Exception:
        return {"favorites": [], "recents": []}


def save_channel_state(path: str | None, state: dict[str, list[dict[str, Any]]]) -> None:
    if not path:
        return
    try:
        _atomic_write_json(path, state)
    except Exception as exc:
        LOGGER.debug("Could not save channel state: %s", exc)


def entry_to_dict(ch: ChannelEntry) -> dict[str, Any]:
    return {
        "label": ch.label,
        "channel_id": ch.channel_id,
        "number": ch.number,
        "categories": list(ch.categories),
        "stream_url": ch.stream_url,
    }


def entry_from_dict(raw: dict[str, Any]) -> ChannelEntry | None:
    label = str(raw.get("label") or "").strip()
    if not label:
        return None
    cid = raw.get("channel_id")
    channel_id = int(cid) if isinstance(cid, int) else None
    cats = raw.get("categories") or []
    cat_tuple = tuple(str(c).strip() for c in cats if str(c).strip())
    return ChannelEntry(
        label=label,
        channel_id=channel_id,
        number=str(raw.get("number") or "").strip(),
        categories=cat_tuple,
        stream_url=str(raw.get("stream_url") or "").strip(),
    )


def toggle_favorite(state_path: str | None, ch: ChannelEntry) -> bool:
    """Toggle ``ch`` in favorites. Returns True if now favorited."""
    state = load_channel_state(state_path)
    favs = [item for item in state["favorites"] if isinstance(item, dict)]
    target_key = ch.key
    remaining = []
    removed = False
    for item in favs:
        existing = entry_from_dict(item)
        if existing and existing.key == target_key:
            removed = True
        else:
            remaining.append(item)
    if not removed:
        remaining.insert(0, entry_to_dict(ch))
    state["favorites"] = remaining
    save_channel_state(state_path, state)
    return not removed


def record_recent(state_path: str | None, ch: ChannelEntry) -> None:
    state = load_channel_state(state_path)
    recs = [item for item in state["recents"] if isinstance(item, dict)]
    target_key = ch.key
    filtered = [
        item
        for item in recs
        if (existing := entry_from_dict(item)) is not None and existing.key != target_key
    ]
    filtered.insert(0, entry_to_dict(ch))
    state["recents"] = filtered[:_MAX_RECENTS]
    save_channel_state(state_path, state)


def _favorite_keys(state: dict[str, list[dict[str, Any]]]) -> set[str]:
    keys: set[str] = set()
    for item in state.get("favorites", []):
        if isinstance(item, dict):
            ent = entry_from_dict(item)
            if ent:
                keys.add(ent.key)
    return keys


def parse_m3u_text(text: str) -> list[ChannelEntry]:
    """Parse standard M3U playlist text into ``ChannelEntry`` objects."""
    entries: list[ChannelEntry] = []
    pending_label = ""
    pending_cats: tuple[str, ...] = ()
    pending_num = ""

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTINF:"):
            attrs = dict(_ATTR_RE.findall(line))
            group_raw = attrs.get("group-title", "").strip()
            cats = tuple(g.strip() for g in group_raw.split(";") if g.strip())
            if not cats:
                cats = ("Uncategorized",)
            pending_cats = cats
            pending_num = attrs.get("tvg-chno", "").strip()
            if "," in line:
                pending_label = line.rsplit(",", 1)[1].strip()
            else:
                pending_label = attrs.get("tvg-name", "").strip()
        elif line.startswith("#"):
            continue
        else:
            if pending_label and (
                line.startswith("http://")
                or line.startswith("https://")
                or line.startswith("pvr://")
            ):
                entries.append(
                    ChannelEntry(
                        label=pending_label,
                        number=pending_num,
                        categories=pending_cats or ("Uncategorized",),
                        stream_url=line,
                    )
                )
            pending_label = ""
            pending_cats = ()
            pending_num = ""
    return entries


def parse_m3u_file(path: str) -> list[ChannelEntry]:
    """Safely read and parse a local M3U file (capped at 10 MB)."""
    if not path or not os.path.isfile(path):
        return []
    if os.path.getsize(path) > _MAX_M3U_BYTES:
        LOGGER.warning("M3U file exceeds %d bytes: %s", _MAX_M3U_BYTES, path)
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return parse_m3u_text(fh.read())
    except OSError as exc:
        LOGGER.debug("Failed to read M3U %s: %s", path, exc)
        return []


def list_categories(channels: list[ChannelEntry]) -> list[tuple[str, int]]:
    """Return sorted ``(category_name, count)`` pairs (highest count first)."""
    counts: dict[str, int] = {}
    for ch in channels:
        cats = ch.categories or ("Uncategorized",)
        for cat in cats:
            counts[cat] = counts.get(cat, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))


def filter_and_search_channels(
    channels: list[ChannelEntry],
    *,
    query: str = "",
    category: str | None = None,
) -> list[ChannelEntry]:
    """Filter by category and rank matching channels by relevance."""
    cat_low = category.strip().lower() if category else ""
    q = query.strip().lower()

    scored: list[tuple[int, str, ChannelEntry]] = []
    for ch in channels:
        if cat_low and cat_low != "all":
            if not any(c.lower() == cat_low for c in (ch.categories or ("Uncategorized",))):
                continue

        if not q:
            scored.append((0, ch.label.lower(), ch))
            continue

        name_low = ch.label.lower()
        num_low = ch.number.lower()
        now_low = ch.now_playing.lower()
        cats_low = " ".join(ch.categories).lower()

        if name_low == q or (num_low and num_low == q):
            score = 0
        elif name_low.startswith(q):
            score = 1
        elif any(tok.startswith(q) for tok in re.split(r"[\s\-_/]+", name_low)):
            score = 2
        elif q in name_low:
            score = 3
        elif q in cats_low:
            score = 4
        elif q in now_low:
            score = 5
        else:
            continue
        scored.append((score, name_low, ch))

    scored.sort(key=lambda item: (item[0], item[1]))
    return [entry for _, _, entry in scored]


def load_pvr_channels(
    *,
    executor: Callable[[str], str] | None = None,
    iptv_data_dir: str | None = None,
) -> list[ChannelEntry]:
    """Load Live TV channels & groups from Kodi PVR, falling back to local M3U cache."""
    # 1. Query Kodi PVR channel groups so every channel gets its exact categories
    groups_res = call_jsonrpc(
        "PVR.GetChannelGroups",
        {"channeltype": "tv"},
        executor=executor,
    )
    groups = (groups_res or {}).get("channelgroups") or []

    by_id: dict[int, ChannelEntry] = {}
    cats_by_id: dict[int, list[str]] = {}

    for grp in groups:
        if not isinstance(grp, dict):
            continue
        gid = grp.get("channelgroupid")
        glabel = str(grp.get("label") or "").strip()
        if not isinstance(gid, int):
            continue
        ch_res = call_jsonrpc(
            "PVR.GetChannels",
            {
                "channelgroupid": gid,
                "properties": ["channelnumber", "broadcastnow", "broadcastnext"],
            },
            executor=executor,
        )
        for raw_ch in (ch_res or {}).get("channels") or []:
            if not isinstance(raw_ch, dict):
                continue
            cid = raw_ch.get("channelid")
            if not isinstance(cid, int):
                continue
            if glabel and glabel.lower() != "all channels":
                cat_list = cats_by_id.setdefault(cid, [])
                if glabel not in cat_list:
                    cat_list.append(glabel)
            if cid not in by_id:
                bnow = raw_ch.get("broadcastnow") or {}
                bnext = raw_ch.get("broadcastnext") or {}
                by_id[cid] = ChannelEntry(
                    label=str(raw_ch.get("label") or "").strip() or f"Channel {cid}",
                    channel_id=cid,
                    number=str(raw_ch.get("channelnumber") or "").strip(),
                    now_playing=str(bnow.get("title") or "").strip() if isinstance(bnow, dict) else "",
                    next_up=str(bnext.get("title") or "").strip() if isinstance(bnext, dict) else "",
                )

    if by_id:
        enriched = [
            ChannelEntry(
                label=ch.label,
                channel_id=ch.channel_id,
                number=ch.number,
                categories=tuple(cats_by_id.get(cid, ["All"])),
                now_playing=ch.now_playing,
                next_up=ch.next_up,
            )
            for cid, ch in by_id.items()
        ]
        enriched.sort(key=lambda c: (int(c.number) if c.number.isdigit() else 999999, c.label.lower()))
        return enriched

    # 2. Fallback: read pvr.iptvsimple local cache M3U if PVR manager isn't ready yet
    if iptv_data_dir and os.path.isdir(iptv_data_dir):
        candidates = sorted(
            (
                os.path.join(iptv_data_dir, name)
                for name in os.listdir(iptv_data_dir)
                if name.startswith("iptv.m3u.cache")
            )
        )
        for cache_path in candidates:
            parsed = parse_m3u_file(cache_path)
            if parsed:
                return parsed
    return []


def play_channel(
    ch: ChannelEntry,
    *,
    state_path: str | None = None,
    executor: Callable[[str], str] | None = None,
) -> bool:
    """Start playing ``ch`` in Kodi and record it in Recent Channels."""
    if ch.channel_id is not None:
        res = call_jsonrpc(
            "Player.Open",
            {"item": {"channelid": ch.channel_id}},
            executor=executor,
        )
    elif ch.stream_url:
        res = call_jsonrpc(
            "Player.Open",
            {"item": {"file": ch.stream_url}},
            executor=executor,
        )
    else:
        return False
    if res is not None:
        record_recent(state_path, ch)
        return True
    return False


def _pick_and_act_on_channel(
    channels: list[ChannelEntry],
    title: str,
    *,
    state_path: str | None,
    speak: Callable[..., None],
) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    if not channels:
        speak("No channels found", interrupt=True)
        xbmcgui.Dialog().notification("Kodi Access", "No matching channels found.", time=3000)
        return

    state = load_channel_state(state_path)
    fav_keys = _favorite_keys(state)
    items = [ch.display_label(is_favorite=(ch.key in fav_keys)) for ch in channels]
    dialog = xbmcgui.Dialog()
    idx = dialog.select(f"{title} ({len(channels)})", items)
    if idx < 0:
        return

    chosen = channels[idx]
    is_fav = chosen.key in fav_keys
    action_labels = [
        f"Play {chosen.label}",
        "Remove from favorites" if is_fav else "Add to favorites",
        "View program details (Now & Next)",
    ]
    action_idx = dialog.select(chosen.label, action_labels)
    if action_idx == 0:
        speak(f"Opening {chosen.label}", interrupt=True)
        if not play_channel(chosen, state_path=state_path):
            speak("Could not start channel", interrupt=True)
    elif action_idx == 1:
        now_fav = toggle_favorite(state_path, chosen)
        msg = f"Added {chosen.label} to favorites" if now_fav else f"Removed {chosen.label} from favorites"
        speak(msg, interrupt=True)
    elif action_idx == 2:
        lines = [f"Channel: {chosen.label}"]
        if chosen.number:
            lines.append(f"Number: {chosen.number}")
        if chosen.categories:
            lines.append(f"Category: {', '.join(chosen.categories)}")
        lines.append(f"Now: {chosen.now_playing or 'Not available'}")
        lines.append(f"Next: {chosen.next_up or 'Not available'}")
        dialog.textviewer(chosen.label, "\n".join(lines))


def open_channel_search(
    *,
    state_path: str | None,
    iptv_data_dir: str | None,
    speak: Callable[..., None],
) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    dialog = xbmcgui.Dialog()
    query = dialog.input("Search channels by name, number, category, or show")
    if not query or not query.strip():
        return
    channels = load_pvr_channels(iptv_data_dir=iptv_data_dir)
    if not channels:
        speak("No Live TV channels available. Configure your PVR playlist first.", interrupt=True)
        return
    matches = filter_and_search_channels(channels, query=query)
    _pick_and_act_on_channel(
        matches,
        f"Results for {query.strip()}",
        state_path=state_path,
        speak=speak,
    )


def open_category_browser(
    *,
    state_path: str | None,
    iptv_data_dir: str | None,
    speak: Callable[..., None],
) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    channels = load_pvr_channels(iptv_data_dir=iptv_data_dir)
    if not channels:
        speak("No Live TV channels available. Configure your PVR playlist first.", interrupt=True)
        return

    categories = list_categories(channels)
    menu = [f"All channels ({len(channels)})"] + [f"{cat} ({cnt})" for cat, cnt in categories]
    dialog = xbmcgui.Dialog()
    cat_idx = dialog.select("Choose channel category", menu)
    if cat_idx < 0:
        return

    selected_cat = None if cat_idx == 0 else categories[cat_idx - 1][0]
    filtered = filter_and_search_channels(channels, category=selected_cat)
    title = "All channels" if selected_cat is None else selected_cat
    # Offer quick filter inside category
    sub_idx = dialog.select(
        f"{title} ({len(filtered)})",
        [f"Browse all ({len(filtered)})", f"Search inside {title}"],
    )
    if sub_idx < 0:
        return
    if sub_idx == 1:
        query = dialog.input(f"Search inside {title}")
        if not query or not query.strip():
            return
        filtered = filter_and_search_channels(filtered, query=query)
        title = f"{title} - {query.strip()}"
    _pick_and_act_on_channel(filtered, title, state_path=state_path, speak=speak)


def open_favorites_browser(
    *,
    state_path: str | None,
    speak: Callable[..., None],
) -> None:
    state = load_channel_state(state_path)
    favs = [e for item in state["favorites"] if isinstance(item, dict) and (e := entry_from_dict(item))]
    if not favs:
        speak("No favorite channels saved yet", interrupt=True)
        return
    _pick_and_act_on_channel(favs, "Favorite channels", state_path=state_path, speak=speak)


def open_recents_browser(
    *,
    state_path: str | None,
    speak: Callable[..., None],
) -> None:
    state = load_channel_state(state_path)
    recs = [e for item in state["recents"] if isinstance(item, dict) and (e := entry_from_dict(item))]
    if not recs:
        speak("No recent channels yet", interrupt=True)
        return
    _pick_and_act_on_channel(recs, "Recent channels", state_path=state_path, speak=speak)
