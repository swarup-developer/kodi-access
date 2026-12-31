"""Accessible Live TV / PVR Channel Search, Category Filter, Zapping Profiles,
Favorites, Recents, Health Checking & EPG Reminder integration.

Works strictly with the user's own configured Kodi PVR source (e.g., an
authorized M3U/IPTV playlist in ``pvr.iptvsimple``). Never bundles
unauthorized stream URLs.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass, field
from typing import Any, Callable

from epg_reminders import EpgReminder, add_reminder, fetch_upcoming_broadcasts
from kodi_rpc import call_jsonrpc
from stream_health import (
    check_streams,
    clear_health_cache,
    is_known_dead,
    load_health_cache,
    save_health_cache,
)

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

    def display_label(self, *, is_favorite: bool = False, is_dead: bool = False) -> str:
        parts: list[str] = []
        if is_favorite:
            parts.append("Favorite")
        if is_dead:
            parts.append("Offline")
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


def load_channel_state(path: str | None) -> dict[str, Any]:
    default: dict[str, Any] = {"favorites": [], "recents": [], "profiles": {}}
    if not path or not os.path.isfile(path):
        return default
    try:
        if os.path.getsize(path) > _MAX_STATE_BYTES:
            return default
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return default
        favs = data.get("favorites") if isinstance(data.get("favorites"), list) else []
        recs = data.get("recents") if isinstance(data.get("recents"), list) else []
        profs = data.get("profiles") if isinstance(data.get("profiles"), dict) else {}
        return {"favorites": favs, "recents": recs, "profiles": profs}
    except Exception:
        return default


def save_channel_state(path: str | None, state: dict[str, Any]) -> None:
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


# --- Quick Channel Zapping Profiles ---

def list_profiles(state_path: str | None) -> list[tuple[str, int]]:
    state = load_channel_state(state_path)
    profs = state.get("profiles") or {}
    pairs = [
        (str(name), len(items) if isinstance(items, list) else 0)
        for name, items in profs.items()
        if str(name).strip()
    ]
    return sorted(pairs, key=lambda kv: kv[0].lower())


def create_profile(state_path: str | None, name: str) -> bool:
    clean = name.strip()
    if not clean:
        return False
    state = load_channel_state(state_path)
    profs = state.setdefault("profiles", {})
    if clean in profs:
        return False
    profs[clean] = []
    save_channel_state(state_path, state)
    return True


def delete_profile(state_path: str | None, name: str) -> bool:
    state = load_channel_state(state_path)
    profs = state.get("profiles") or {}
    if name not in profs:
        return False
    del profs[name]
    save_channel_state(state_path, state)
    return True


def get_profile_channels(state_path: str | None, name: str) -> list[ChannelEntry]:
    state = load_channel_state(state_path)
    raw_list = (state.get("profiles") or {}).get(name) or []
    return [e for item in raw_list if isinstance(item, dict) and (e := entry_from_dict(item))]


def toggle_channel_in_profile(state_path: str | None, profile_name: str, ch: ChannelEntry) -> bool:
    """Add or remove ``ch`` from a named zapping profile. Returns True if now in profile."""
    state = load_channel_state(state_path)
    profs = state.setdefault("profiles", {})
    raw_list = [item for item in (profs.get(profile_name) or []) if isinstance(item, dict)]
    remaining = []
    removed = False
    for item in raw_list:
        existing = entry_from_dict(item)
        if existing and existing.key == ch.key:
            removed = True
        else:
            remaining.append(item)
    if not removed:
        remaining.append(entry_to_dict(ch))
    profs[profile_name] = remaining
    save_channel_state(state_path, state)
    return not removed


def _favorite_keys(state: dict[str, Any]) -> set[str]:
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


def _load_m3u_url_map(iptv_data_dir: str | None) -> dict[str, str]:
    """Map lowercased channel names to stream URLs from local M3U cache for health checks."""
    if not iptv_data_dir or not os.path.isdir(iptv_data_dir):
        return {}
    url_map: dict[str, str] = {}
    for name in sorted(os.listdir(iptv_data_dir)):
        if name.startswith("iptv.m3u.cache"):
            for ent in parse_m3u_file(os.path.join(iptv_data_dir, name)):
                if ent.stream_url:
                    url_map.setdefault(ent.label.lower(), ent.stream_url)
    return url_map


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
    health_cache: dict[str, dict[str, Any]] | None = None,
    hide_dead: bool = False,
) -> list[ChannelEntry]:
    """Filter by category/health and rank matching channels by relevance."""
    cat_low = category.strip().lower() if category else ""
    q = query.strip().lower()

    scored: list[tuple[int, str, ChannelEntry]] = []
    for ch in channels:
        if hide_dead and health_cache and is_known_dead(health_cache, ch.key):
            continue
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
    url_map = _load_m3u_url_map(iptv_data_dir)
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
                label = str(raw_ch.get("label") or "").strip() or f"Channel {cid}"
                by_id[cid] = ChannelEntry(
                    label=label,
                    channel_id=cid,
                    number=str(raw_ch.get("channelnumber") or "").strip(),
                    now_playing=str(bnow.get("title") or "").strip() if isinstance(bnow, dict) else "",
                    next_up=str(bnext.get("title") or "").strip() if isinstance(bnext, dict) else "",
                    stream_url=url_map.get(label.lower(), ""),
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
                stream_url=ch.stream_url,
            )
            for cid, ch in by_id.items()
        ]
        enriched.sort(key=lambda c: (int(c.number) if c.number.isdigit() else 999999, c.label.lower()))
        return enriched

    if iptv_data_dir and os.path.isdir(iptv_data_dir):
        candidates = sorted(
            os.path.join(iptv_data_dir, name)
            for name in os.listdir(iptv_data_dir)
            if name.startswith("iptv.m3u.cache")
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
    reminders_path: str | None = None,
    health_cache_path: str | None = None,
    speak: Callable[..., None],
) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    if not channels:
        speak("No channels found", interrupt=True)
        xbmcgui.Dialog().notification("Kodi Access", "No matching channels found.", time=3000)
        return

    state = load_channel_state(state_path)
    fav_keys = _favorite_keys(state)
    hcache = load_health_cache(health_cache_path)
    items = [
        ch.display_label(
            is_favorite=(ch.key in fav_keys),
            is_dead=is_known_dead(hcache, ch.key),
        )
        for ch in channels
    ]
    dialog = xbmcgui.Dialog()
    idx = dialog.select(f"{title} ({len(channels)})", items)
    if idx < 0:
        return

    chosen = channels[idx]
    is_fav = chosen.key in fav_keys
    action_labels = [
        f"Play {chosen.label}",
        "Remove from favorites" if is_fav else "Add to favorites",
        "Add / remove in zapping profile",
        "Set reminder for upcoming show",
        "View program details (Now & Next)",
    ]
    action_idx = dialog.select(chosen.label, action_labels)
    if action_idx == 0:
        speak(f"Opening {chosen.label}", interrupt=True)
        if not play_channel(chosen, state_path=state_path):
            # Mark stream offline in health cache and offer next channel
            if health_cache_path:
                import time as _time

                hcache[chosen.key] = {"ok": False, "status": 0, "checked_at": _time.time()}
                save_health_cache(health_cache_path, hcache)
            next_idx = idx + 1
            if next_idx < len(channels):
                next_ch = channels[next_idx]
                if dialog.yesno(
                    "Channel Offline",
                    f"{chosen.label} could not be opened and was marked offline.\nTry next channel ({next_ch.label})?",
                    nolabel="No",
                    yeslabel="Play next",
                ):
                    speak(f"Opening {next_ch.label}", interrupt=True)
                    play_channel(next_ch, state_path=state_path)
            else:
                speak("Could not start channel", interrupt=True)
    elif action_idx == 1:
        now_fav = toggle_favorite(state_path, chosen)
        msg = (
            f"Added {chosen.label} to favorites"
            if now_fav
            else f"Removed {chosen.label} from favorites"
        )
        speak(msg, interrupt=True)
    elif action_idx == 2:
        profs = list_profiles(state_path)
        menu = [f"{name} ({cnt})" for name, cnt in profs] + ["Create new profile"]
        pidx = dialog.select("Select zapping profile", menu)
        if pidx < 0:
            return
        if pidx == len(profs):
            pname = dialog.input("New profile name (e.g. Morning News)")
            if not pname or not pname.strip():
                return
            pname = pname.strip()
            create_profile(state_path, pname)
        else:
            pname = profs[pidx][0]
        added = toggle_channel_in_profile(state_path, pname, chosen)
        speak(
            f"{'Added to' if added else 'Removed from'} {pname}",
            interrupt=True,
        )
    elif action_idx == 3:
        if chosen.channel_id is None:
            speak("Reminders require a PVR channel", interrupt=True)
            return
        upcoming = fetch_upcoming_broadcasts(chosen.channel_id)
        if not upcoming:
            speak("No upcoming program guide data found for this channel", interrupt=True)
            return
        labels = [
            f"{b['title']} ({b['starttime'][11:16] if len(b['starttime']) >= 16 else b['starttime']})"
            for b in upcoming
        ]
        bidx = dialog.select(f"Upcoming on {chosen.label}", labels)
        if bidx >= 0:
            picked = upcoming[bidx]
            rem = EpgReminder(
                channel_id=chosen.channel_id,
                channel_name=chosen.label,
                title=picked["title"],
                start_ts=picked["start_ts"],
            )
            if add_reminder(reminders_path, rem):
                speak(f"Reminder set for {picked['title']}", interrupt=True)
            else:
                speak("Reminder already exists", interrupt=True)
    elif action_idx == 4:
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
    reminders_path: str | None = None,
    health_cache_path: str | None = None,
    hide_dead: bool = False,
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
    hcache = load_health_cache(health_cache_path)
    matches = filter_and_search_channels(
        channels, query=query, health_cache=hcache, hide_dead=hide_dead
    )
    _pick_and_act_on_channel(
        matches,
        f"Results for {query.strip()}",
        state_path=state_path,
        reminders_path=reminders_path,
        health_cache_path=health_cache_path,
        speak=speak,
    )


def open_category_browser(
    *,
    state_path: str | None,
    iptv_data_dir: str | None,
    reminders_path: str | None = None,
    health_cache_path: str | None = None,
    hide_dead: bool = False,
    speak: Callable[..., None],
) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    channels = load_pvr_channels(iptv_data_dir=iptv_data_dir)
    if not channels:
        speak("No Live TV channels available. Configure your PVR playlist first.", interrupt=True)
        return

    hcache = load_health_cache(health_cache_path)
    visible = filter_and_search_channels(channels, health_cache=hcache, hide_dead=hide_dead)
    categories = list_categories(visible)
    menu = [f"All channels ({len(visible)})"] + [f"{cat} ({cnt})" for cat, cnt in categories]
    dialog = xbmcgui.Dialog()
    cat_idx = dialog.select("Choose channel category", menu)
    if cat_idx < 0:
        return

    selected_cat = None if cat_idx == 0 else categories[cat_idx - 1][0]
    filtered = filter_and_search_channels(
        visible, category=selected_cat, health_cache=hcache, hide_dead=hide_dead
    )
    title = "All channels" if selected_cat is None else selected_cat
    sub_idx = dialog.select(
        f"{title} ({len(filtered)})",
        [
            f"Browse all ({len(filtered)})",
            f"Search inside {title}",
            f"Check stream health for {title}",
        ],
    )
    if sub_idx < 0:
        return
    if sub_idx == 1:
        query = dialog.input(f"Search inside {title}")
        if not query or not query.strip():
            return
        filtered = filter_and_search_channels(filtered, query=query)
        title = f"{title} - {query.strip()}"
    elif sub_idx == 2:
        items_to_check = [(ch.key, ch.stream_url) for ch in filtered if ch.stream_url]
        if not items_to_check:
            speak("No stream URLs available to check for this category", interrupt=True)
            return
        speak(f"Checking {len(items_to_check)} channels. Please wait.", interrupt=True)
        alive, dead = check_streams(items_to_check, cache_path=health_cache_path)
        speak(f"Health check done. {alive} working, {dead} offline.", interrupt=True)
        return
    _pick_and_act_on_channel(
        filtered,
        title,
        state_path=state_path,
        reminders_path=reminders_path,
        health_cache_path=health_cache_path,
        speak=speak,
    )


def open_favorites_browser(
    *,
    state_path: str | None,
    reminders_path: str | None = None,
    health_cache_path: str | None = None,
    speak: Callable[..., None],
) -> None:
    state = load_channel_state(state_path)
    favs = [
        e for item in state["favorites"] if isinstance(item, dict) and (e := entry_from_dict(item))
    ]
    if not favs:
        speak("No favorite channels saved yet", interrupt=True)
        return
    _pick_and_act_on_channel(
        favs,
        "Favorite channels",
        state_path=state_path,
        reminders_path=reminders_path,
        health_cache_path=health_cache_path,
        speak=speak,
    )


def open_recents_browser(
    *,
    state_path: str | None,
    reminders_path: str | None = None,
    health_cache_path: str | None = None,
    speak: Callable[..., None],
) -> None:
    state = load_channel_state(state_path)
    recs = [
        e for item in state["recents"] if isinstance(item, dict) and (e := entry_from_dict(item))
    ]
    if not recs:
        speak("No recent channels yet", interrupt=True)
        return
    _pick_and_act_on_channel(
        recs,
        "Recent channels",
        state_path=state_path,
        reminders_path=reminders_path,
        health_cache_path=health_cache_path,
        speak=speak,
    )


def open_profiles_browser(
    *,
    state_path: str | None,
    reminders_path: str | None = None,
    health_cache_path: str | None = None,
    speak: Callable[..., None],
) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    dialog = xbmcgui.Dialog()
    profs = list_profiles(state_path)
    menu = [f"{name} ({cnt} channels)" for name, cnt in profs] + [
        "Create new zapping profile",
        "Delete a profile",
    ]
    idx = dialog.select("Quick Channel Zapping Profiles", menu)
    if idx < 0:
        return
    if idx == len(profs):
        name = dialog.input("Profile name (e.g. Morning News, Music, Kids)")
        if name and name.strip():
            if create_profile(state_path, name.strip()):
                speak(f"Created profile {name.strip()}", interrupt=True)
            else:
                speak("Profile already exists", interrupt=True)
        return
    if idx == len(profs) + 1:
        if not profs:
            speak("No profiles to delete", interrupt=True)
            return
        didx = dialog.select("Delete which profile?", [n for n, _ in profs])
        if didx >= 0:
            delete_profile(state_path, profs[didx][0])
            speak(f"Deleted {profs[didx][0]}", interrupt=True)
        return

    pname = profs[idx][0]
    channels = get_profile_channels(state_path, pname)
    if not channels:
        speak(f"{pname} is empty. Add channels from Channel Search.", interrupt=True)
        return
    _pick_and_act_on_channel(
        channels,
        pname,
        state_path=state_path,
        reminders_path=reminders_path,
        health_cache_path=health_cache_path,
        speak=speak,
    )


def open_health_menu(
    *,
    iptv_data_dir: str | None,
    health_cache_path: str | None,
    hide_dead: bool,
    on_toggle_hide_dead: Callable[[bool], None],
    speak: Callable[..., None],
) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    hcache = load_health_cache(health_cache_path)
    dead_cnt = sum(1 for v in hcache.values() if isinstance(v, dict) and not v.get("ok", True))
    ok_cnt = sum(1 for v in hcache.values() if isinstance(v, dict) and v.get("ok", True))
    menu = [
        f"Hide offline channels: {'ON' if hide_dead else 'OFF'} (toggle)",
        f"Check all channels now ({ok_cnt} working, {dead_cnt} offline cached)",
        "Clear health cache",
    ]
    idx = xbmcgui.Dialog().select("Stream Health Checker", menu)
    if idx == 0:
        on_toggle_hide_dead(not hide_dead)
        speak(f"Hide offline channels {'on' if not hide_dead else 'off'}", interrupt=True)
    elif idx == 1:
        channels = load_pvr_channels(iptv_data_dir=iptv_data_dir)
        items = [(ch.key, ch.stream_url) for ch in channels if ch.stream_url]
        if not items:
            speak("No stream URLs available to check", interrupt=True)
            return
        speak(f"Testing {len(items)} channels in background.", interrupt=True)
        alive, dead = check_streams(items, cache_path=health_cache_path)
        speak(f"Finished. {alive} working, {dead} offline.", interrupt=True)
    elif idx == 2:
        clear_health_cache(health_cache_path)
        speak("Health cache cleared", interrupt=True)


def open_now_and_next_guide(
    *,
    state_path: str | None,
    iptv_data_dir: str | None,
    reminders_path: str | None = None,
    health_cache_path: str | None = None,
    speak: Callable[..., None],
) -> None:
    """Flat radio-guide view showing what's airing right now across Favorites or a Profile."""
    import xbmcgui  # type: ignore[import-not-found]

    dialog = xbmcgui.Dialog()
    state = load_channel_state(state_path)
    favs = [
        e for item in state["favorites"] if isinstance(item, dict) and (e := entry_from_dict(item))
    ]
    profs = list_profiles(state_path)
    sources: list[tuple[str, list[ChannelEntry]]] = []
    if favs:
        sources.append(("Favorite channels", favs))
    for pname, _ in profs:
        pch = get_profile_channels(state_path, pname)
        if pch:
            sources.append((pname, pch))

    if not sources:
        speak("Save some favorites or a zapping profile first to use Now and Next Guide", interrupt=True)
        return

    src_idx = 0
    if len(sources) > 1:
        src_idx = dialog.select(
            "Now and Next Guide source", [f"{label} ({len(chs)})" for label, chs in sources]
        )
        if src_idx < 0:
            return

    title, selected_channels = sources[src_idx]
    # Enrich with live EPG data from Kodi PVR where available
    live_by_id = {
        ch.channel_id: ch
        for ch in load_pvr_channels(iptv_data_dir=iptv_data_dir)
        if ch.channel_id is not None
    }
    enriched = [
        live_by_id.get(ch.channel_id, ch) if ch.channel_id is not None else ch
        for ch in selected_channels
    ]
    _pick_and_act_on_channel(
        enriched,
        f"Now & Next: {title}",
        state_path=state_path,
        reminders_path=reminders_path,
        health_cache_path=health_cache_path,
        speak=speak,
    )
