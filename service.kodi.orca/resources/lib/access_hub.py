"""Interactive Kodi Access Hub: quick command palette for everyday accessibility.

Combines Live TV Channel Finder, Accessible Add-on Manager, Media Search &
Continue Watching, Now Playing controls, Sleep Timer, and Screen Reader tools
in a single fast, flat, spoken dialog menu.
"""

from __future__ import annotations

from typing import Callable

from addon_manager import open_addon_manager
from channel_finder import (
    open_category_browser,
    open_channel_search,
    open_favorites_browser,
    open_recents_browser,
)
from kodi_rpc import call_jsonrpc


def search_media_items(
    query: str,
    *,
    executor: Callable[[str], str] | None = None,
) -> list[tuple[str, dict[str, object]]]:
    """Search movies, TV shows, and songs via JSON-RPC. Returns ``(label, open_item)``."""
    q = query.strip()
    if not q:
        return []
    results: list[tuple[str, dict[str, object]]] = []

    movies = call_jsonrpc(
        "VideoLibrary.GetMovies",
        {
            "filter": {"field": "title", "operator": "contains", "value": q},
            "properties": ["year"],
            "limits": {"start": 0, "end": 25},
        },
        executor=executor,
    )
    for m in (movies or {}).get("movies") or []:
        if isinstance(m, dict) and isinstance(m.get("movieid"), int):
            yr = f" ({m['year']})" if m.get("year") else ""
            results.append((f"Movie: {m.get('label', 'Movie')}{yr}", {"movieid": m["movieid"]}))

    songs = call_jsonrpc(
        "AudioLibrary.GetSongs",
        {
            "filter": {"field": "title", "operator": "contains", "value": q},
            "properties": ["artist"],
            "limits": {"start": 0, "end": 25},
        },
        executor=executor,
    )
    for s in (songs or {}).get("songs") or []:
        if isinstance(s, dict) and isinstance(s.get("songid"), int):
            art = ", ".join(s.get("artist") or []) if isinstance(s.get("artist"), list) else ""
            extra = f" by {art}" if art else ""
            results.append((f"Song: {s.get('label', 'Song')}{extra}", {"songid": s["songid"]}))

    return results


def fetch_continue_watching(
    *,
    executor: Callable[[str], str] | None = None,
) -> list[tuple[str, dict[str, object]]]:
    """Fetch in-progress movies and episodes so users can resume in one click."""
    results: list[tuple[str, dict[str, object]]] = []

    movies = call_jsonrpc(
        "VideoLibrary.GetMovies",
        {
            "filter": {"field": "inprogress", "operator": "true", "value": ""},
            "properties": ["year"],
            "limits": {"start": 0, "end": 20},
        },
        executor=executor,
    )
    for m in (movies or {}).get("movies") or []:
        if isinstance(m, dict) and isinstance(m.get("movieid"), int):
            results.append((f"Resume movie: {m.get('label', 'Movie')}", {"movieid": m["movieid"]}))

    eps = call_jsonrpc(
        "VideoLibrary.GetEpisodes",
        {
            "filter": {"field": "inprogress", "operator": "true", "value": ""},
            "properties": ["showtitle", "season", "episode"],
            "limits": {"start": 0, "end": 20},
        },
        executor=executor,
    )
    for ep in (eps or {}).get("episodes") or []:
        if isinstance(ep, dict) and isinstance(ep.get("episodeid"), int):
            show = str(ep.get("showtitle") or "").strip()
            se = f"S{ep.get('season', 0)}E{ep.get('episode', 0)}"
            results.append((f"Resume {show} {se}: {ep.get('label', '')}", {"episodeid": ep["episodeid"]}))

    return results


def _open_media_search(speak: Callable[..., None]) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    dialog = xbmcgui.Dialog()
    query = dialog.input("Search movies and music")
    if not query or not query.strip():
        return
    items = search_media_items(query)
    if not items:
        speak("No matching movies or music found", interrupt=True)
        return
    idx = dialog.select(f"Media results ({len(items)})", [lbl for lbl, _ in items])
    if idx >= 0:
        label, open_item = items[idx]
        speak(f"Playing {label}", interrupt=True)
        call_jsonrpc("Player.Open", {"item": open_item})


def _open_continue_watching(speak: Callable[..., None]) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    items = fetch_continue_watching()
    if not items:
        speak("Nothing in progress yet", interrupt=True)
        return
    idx = xbmcgui.Dialog().select("Continue watching", [lbl for lbl, _ in items])
    if idx >= 0:
        label, open_item = items[idx]
        speak(label, interrupt=True)
        call_jsonrpc("Player.Open", {"item": open_item})


def _open_playback_controls(speak: Callable[..., None]) -> None:
    import xbmc  # type: ignore[import-not-found]
    import xbmcgui  # type: ignore[import-not-found]

    if not xbmc.getCondVisibility("Player.HasMedia"):
        speak("Nothing is playing right now", interrupt=True)
        return

    options = [
        "Play / Pause",
        "Jump forward 30 seconds",
        "Jump back 30 seconds",
        "Jump forward 5 minutes",
        "Jump back 5 minutes",
        "Next audio track",
        "Toggle subtitles",
        "Next subtitle track",
        "Stop playback",
    ]
    idx = xbmcgui.Dialog().select("Now Playing controls", options)
    if idx == 0:
        xbmc.executebuiltin("Action(PlayPause)")
    elif idx == 1:
        xbmc.executebuiltin("PlayerControl(Seek(+30))")
    elif idx == 2:
        xbmc.executebuiltin("PlayerControl(Seek(-30))")
    elif idx == 3:
        xbmc.executebuiltin("PlayerControl(Seek(+300))")
    elif idx == 4:
        xbmc.executebuiltin("PlayerControl(Seek(-300))")
    elif idx == 5:
        xbmc.executebuiltin("Action(AudioNextLanguage)")
        speak("Switched audio track", interrupt=True)
    elif idx == 6:
        xbmc.executebuiltin("Action(ShowSubtitles)")
        speak("Toggled subtitles", interrupt=True)
    elif idx == 7:
        xbmc.executebuiltin("Action(NextSubtitle)")
        speak("Switched subtitle track", interrupt=True)
    elif idx == 8:
        xbmc.executebuiltin("PlayerControl(Stop)")
        speak("Stopped", interrupt=True)


def _open_sleep_timer(
    set_sleep_timer: Callable[[int], None],
    remaining_minutes: Callable[[], int],
    speak: Callable[..., None],
) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    rem = remaining_minutes()
    title = f"Sleep timer ({rem} min left)" if rem > 0 else "Sleep timer"
    choices = [15, 30, 45, 60, 0]
    labels = ["15 minutes", "30 minutes", "45 minutes", "60 minutes", "Cancel sleep timer"]
    idx = xbmcgui.Dialog().select(title, labels)
    if idx < 0:
        return
    mins = choices[idx]
    set_sleep_timer(mins)
    if mins > 0:
        speak(f"Sleep timer set for {mins} minutes", interrupt=True)
    else:
        speak("Sleep timer cancelled", interrupt=True)


def open_access_hub(
    *,
    state_path: str | None,
    iptv_data_dir: str | None,
    speak: Callable[..., None],
    set_sleep_timer: Callable[[int], None],
    sleep_remaining_minutes: Callable[[], int],
    on_command: Callable[[str], None],
) -> None:
    """Open the main interactive Kodi Access Hub dialog."""
    import xbmc  # type: ignore[import-not-found]
    import xbmcgui  # type: ignore[import-not-found]

    rem = sleep_remaining_minutes()
    sleep_label = f"Sleep timer ({rem} min left)" if rem > 0 else "Sleep timer"
    menu = [
        "Live TV: Search channels",
        "Live TV: Browse channels by category",
        "Live TV: Favorite channels",
        "Live TV: Recent channels",
        "Add-ons: Accessible Add-on Manager",
        "Add-ons: Install from ZIP file",
        "Media: Search movies and music",
        "Media: Continue watching",
        "Playback: Now Playing controls",
        sleep_label,
        "Reader: Check for updates",
        "Reader: Open settings",
        "Reader: Status & version",
        "Reader: Restart screen reader",
        "Reader: Read shortcut help",
    ]
    idx = xbmcgui.Dialog().select("Kodi Access Hub", menu)
    if idx < 0:
        return
    if idx == 0:
        open_channel_search(state_path=state_path, iptv_data_dir=iptv_data_dir, speak=speak)
    elif idx == 1:
        open_category_browser(state_path=state_path, iptv_data_dir=iptv_data_dir, speak=speak)
    elif idx == 2:
        open_favorites_browser(state_path=state_path, speak=speak)
    elif idx == 3:
        open_recents_browser(state_path=state_path, speak=speak)
    elif idx == 4:
        open_addon_manager(speak=speak)
    elif idx == 5:
        speak("Opening file browser to install ZIP", interrupt=True)
        xbmc.executebuiltin("InstallFromZip")
    elif idx == 6:
        _open_media_search(speak)
    elif idx == 7:
        _open_continue_watching(speak)
    elif idx == 8:
        _open_playback_controls(speak)
    elif idx == 9:
        _open_sleep_timer(set_sleep_timer, sleep_remaining_minutes, speak)
    elif idx == 10:
        on_command("CHECK_UPDATE")
    elif idx == 11:
        on_command("SETTINGS")
    elif idx == 12:
        on_command("STATUS")
    elif idx == 13:
        on_command("RELOAD")
    elif idx == 14:
        on_command("HELP")
