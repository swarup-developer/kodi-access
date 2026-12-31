"""Interactive Kodi Access Hub & dedicated Accessible Media Player interface.

Brings together:
- Accessible Media Player (Ctrl+Shift+M): clean audio/subtitle track pickers,
  Smart Subtitle Reader + volume ducking toggles, seek, channel zapping, volume
- Live TV Channel Search, Category Filter, Quick Zapping Profiles, Favorites,
  Recents, EPG Reminders, and Dead-Stream Health Checker
- Accessible Add-on Manager & Quick Installer
- Media Search & Continue Watching
- Sleep Timer & Backup/Restore
"""

from __future__ import annotations

import os
import time
from typing import Any, Callable

from addon_manager import open_addon_manager
from backup_restore import export_backup, import_backup
from channel_finder import (
    open_category_browser,
    open_channel_search,
    open_favorites_browser,
    open_health_menu,
    open_now_and_next_guide,
    open_profiles_browser,
    open_recents_browser,
    play_channel,
)
from diagnostics import build_diagnostics_text, save_diagnostics_report
from epg_reminders import load_reminders, remove_reminder
from kodi_rpc import call_jsonrpc


def search_media_items(
    query: str,
    *,
    executor: Callable[[str], str] | None = None,
) -> list[tuple[str, dict[str, object]]]:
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


def _pick_audio_track(playerid: int, speak: Callable[..., None]) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    props = call_jsonrpc(
        "Player.GetProperties",
        {"playerid": playerid, "properties": ["audiostreams", "currentaudiostream"]},
    )
    streams = (props or {}).get("audiostreams") or []
    if not streams:
        speak("No audio tracks reported", interrupt=True)
        return
    cur = ((props or {}).get("currentaudiostream") or {}).get("index")
    labels = [
        f"{'(active) ' if s.get('index') == cur else ''}"
        f"{s.get('name') or s.get('language') or 'Track'} {s.get('codec', '')}".strip()
        for s in streams
        if isinstance(s, dict)
    ]
    idx = xbmcgui.Dialog().select("Select audio track", labels)
    if idx >= 0:
        call_jsonrpc(
            "Player.SetAudioStream",
            {"playerid": playerid, "stream": streams[idx].get("index", idx)},
        )
        speak(f"Audio set to {labels[idx].replace('(active) ', '')}", interrupt=True)


def _pick_subtitle_track(playerid: int, speak: Callable[..., None]) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    props = call_jsonrpc(
        "Player.GetProperties",
        {"playerid": playerid, "properties": ["subtitles", "currentsubtitle", "subtitleenabled"]},
    )
    subs = (props or {}).get("subtitles") or []
    cur = ((props or {}).get("currentsubtitle") or {}).get("index")
    sub_on = bool((props or {}).get("subtitleenabled", False))
    labels = ["Subtitles Off" if not sub_on else "Turn subtitles off"]
    for s in subs:
        if isinstance(s, dict):
            mark = "(active) " if (sub_on and s.get("index") == cur) else ""
            name = s.get("name") or s.get("language") or f"Track {s.get('index', 0)}"
            labels.append(f"{mark}{name}")
    idx = xbmcgui.Dialog().select("Select subtitle track", labels)
    if idx == 0:
        call_jsonrpc("Player.SetSubtitle", {"playerid": playerid, "subtitle": "off"})
        speak("Subtitles off", interrupt=True)
    elif idx > 0:
        chosen = subs[idx - 1]
        call_jsonrpc(
            "Player.SetSubtitle",
            {"playerid": playerid, "subtitle": chosen.get("index", idx - 1), "enable": True},
        )
        speak(f"Subtitles set to {labels[idx].replace('(active) ', '')}", interrupt=True)


def open_accessible_player(
    *,
    speak: Callable[..., None],
    subtitle_reader_enabled: bool = False,
    subtitle_duck_enabled: bool = True,
    ducking_preset: str = "balanced",
    on_toggle_subtitle_reader: Callable[[bool], None] | None = None,
    on_toggle_subtitle_duck: Callable[[bool], None] | None = None,
    on_set_ducking_preset: Callable[[str], None] | None = None,
    subtitle_status: str = "",
) -> None:
    """Clean, fully spoken Media Player control panel (replaces empty icon OSD)."""
    import xbmc  # type: ignore[import-not-found]
    import xbmcgui  # type: ignore[import-not-found]

    if not xbmc.getCondVisibility("Player.HasMedia"):
        speak("Nothing is playing right now", interrupt=True)
        return

    is_video = bool(xbmc.getCondVisibility("Player.HasVideo"))
    is_paused = bool(xbmc.getCondVisibility("Player.Paused"))
    is_livetv = bool(xbmc.getCondVisibility("VideoPlayer.Content(livetv)"))
    playerid = 1 if is_video else 0

    title = xbmc.getInfoLabel("Player.Title") or "Media"
    cur_time = xbmc.getInfoLabel("Player.Time") or ""
    duration = xbmc.getInfoLabel("Player.Duration") or ""
    state_word = "Paused" if is_paused else "Playing"
    header = f"{state_word}: {title}" + (f" ({cur_time} / {duration})" if cur_time and duration else "")

    options = [
        "Resume playback" if is_paused else "Pause playback",
        "Jump forward 10 seconds",
        "Jump back 10 seconds",
        "Jump forward 30 seconds",
        "Jump back 30 seconds",
        "Jump forward 5 minutes",
        "Jump back 5 minutes",
        "Choose audio track",
        "Choose subtitle track",
        f"Smart Subtitle Reader: {'ON' if subtitle_reader_enabled else 'OFF'}"
        + (f" ({subtitle_status})" if subtitle_status else ""),
        f"Audio ducking (VoiceOver-style): {ducking_preset}",
        "Volume: Mute / Unmute",
        "Volume: 50% / 80% / 100%",
        "Next channel" if is_livetv else "Next track",
        "Previous channel" if is_livetv else "Previous track",
        "Stop playback",
    ]
    idx = xbmcgui.Dialog().select(header, options)
    if idx < 0:
        return
    if idx == 0:
        xbmc.executebuiltin("Action(PlayPause)")
    elif idx == 1:
        xbmc.executebuiltin("PlayerControl(Seek(+10))")
    elif idx == 2:
        xbmc.executebuiltin("PlayerControl(Seek(-10))")
    elif idx == 3:
        xbmc.executebuiltin("PlayerControl(Seek(+30))")
    elif idx == 4:
        xbmc.executebuiltin("PlayerControl(Seek(-30))")
    elif idx == 5:
        xbmc.executebuiltin("PlayerControl(Seek(+300))")
    elif idx == 6:
        xbmc.executebuiltin("PlayerControl(Seek(-300))")
    elif idx == 7:
        _pick_audio_track(playerid, speak)
    elif idx == 8:
        _pick_subtitle_track(playerid, speak)
    elif idx == 9 and on_toggle_subtitle_reader is not None:
        new_val = not subtitle_reader_enabled
        on_toggle_subtitle_reader(new_val)
        speak(f"Smart subtitle reader {'on' if new_val else 'off'}", interrupt=True)
    elif idx == 10 and on_set_ducking_preset is not None:
        preset_ids = ["off", "subtle", "balanced", "deep"]
        preset_labels = [
            "Off",
            "Subtle (70% volume)",
            "VoiceOver Balanced (45% volume)",
            "Deep (22% volume)",
        ]
        pidx = xbmcgui.Dialog().select("Audio ducking preset", preset_labels)
        if pidx >= 0:
            on_set_ducking_preset(preset_ids[pidx])
            speak(f"Audio ducking {preset_labels[pidx]}", interrupt=True)
    elif idx == 11:
        xbmc.executebuiltin("Mute")
    elif idx == 12:
        vidx = xbmcgui.Dialog().select("Set volume", ["25%", "50%", "75%", "100%"])
        if vidx >= 0:
            vol = [25, 50, 75, 100][vidx]
            call_jsonrpc("Application.SetVolume", {"volume": vol})
            speak(f"Volume {vol} percent", interrupt=True)
    elif idx == 13:
        xbmc.executebuiltin("Action(ChannelUp)" if is_livetv else "PlayerControl(Next)")
    elif idx == 14:
        xbmc.executebuiltin("Action(ChannelDown)" if is_livetv else "PlayerControl(Previous)")
    elif idx == 15:
        xbmc.executebuiltin("PlayerControl(Stop)")
        speak("Stopped", interrupt=True)


def _open_reminders_menu(
    reminders_path: str | None,
    state_path: str | None,
    speak: Callable[..., None],
) -> None:
    import xbmcgui  # type: ignore[import-not-found]
    from channel_finder import ChannelEntry

    reminders = load_reminders(reminders_path)
    if not reminders:
        speak("No EPG reminders set. Open any channel in Channel Finder to add one.", interrupt=True)
        return
    labels = [r.display_label() for r in reminders]
    idx = xbmcgui.Dialog().select("EPG Reminders", labels)
    if idx < 0:
        return
    rem = reminders[idx]
    act = xbmcgui.Dialog().select(
        rem.title,
        [f"Switch to {rem.channel_name} now", "Cancel this reminder"],
    )
    if act == 0:
        play_channel(
            ChannelEntry(label=rem.channel_name, channel_id=rem.channel_id),
            state_path=state_path,
        )
        speak(f"Switching to {rem.channel_name}", interrupt=True)
    elif act == 1:
        remove_reminder(reminders_path, rem.key)
        speak("Reminder cancelled", interrupt=True)


def _open_backup_restore_menu(
    profile_dir: str,
    addon: Any,
    version: str,
    on_restored: Callable[[], None],
    speak: Callable[..., None],
) -> None:
    import xbmcgui  # type: ignore[import-not-found]

    dialog = xbmcgui.Dialog()
    idx = dialog.select(
        "Backup & Restore",
        ["Export backup JSON", "Restore from backup JSON"],
    )
    if idx == 0:
        folder = dialog.browse(0, "Choose folder to save backup", "files")
        if not folder:
            return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = os.path.join(folder, f"kodi-access-backup-{stamp}.json")
        try:
            export_backup(profile_dir, dest, addon=addon, version=version)
            speak("Backup exported successfully", interrupt=True)
            dialog.notification("Kodi Access", f"Saved {os.path.basename(dest)}", time=3500)
        except Exception:
            speak("Backup export failed", interrupt=True)
    elif idx == 1:
        src = dialog.browse(1, "Select backup JSON file", "files", ".json")
        if not src:
            return
        try:
            n_files, n_settings = import_backup(src, profile_dir, addon=addon)
            on_restored()
            speak(
                f"Restored {n_files} data files and {n_settings} settings",
                interrupt=True,
            )
        except Exception:
            speak("Backup restore failed", interrupt=True)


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
    profile_dir: str,
    state_path: str | None,
    reminders_path: str | None,
    health_cache_path: str | None,
    iptv_data_dir: str | None,
    addon: Any,
    version: str,
    hide_dead_channels: bool,
    subtitle_reader_enabled: bool,
    subtitle_duck_enabled: bool,
    subtitle_status: str,
    ducking_preset: str = "balanced",
    brief_mode: bool = False,
    kodi_log_path: str | None = None,
    active_backend: str = "",
    settings_summary: dict[str, Any] | None = None,
    on_toggle_hide_dead: Callable[[bool], None],
    on_toggle_subtitle_reader: Callable[[bool], None],
    on_toggle_subtitle_duck: Callable[[bool], None],
    on_set_ducking_preset: Callable[[str], None] | None = None,
    on_toggle_brief_mode: Callable[[], None] | None = None,
    on_run_wizard: Callable[[], None] | None = None,
    on_backup_restored: Callable[[], None],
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
        "Media Player: Accessible Now Playing Controls",
        "Live TV: Search channels",
        "Live TV: Browse channels by category",
        "Live TV: Quick Zapping Profiles",
        "Live TV: Favorite channels",
        "Live TV: Recent channels",
        "Live TV: Now & Next Guide",
        "Live TV: EPG Reminders",
        "Live TV: Dead-Stream Health Checker",
        "Add-ons: Accessible Add-on Manager",
        "Add-ons: Install from ZIP file",
        "Media: Search movies and music",
        "Media: Continue watching",
        sleep_label,
        "Data: Backup & Restore",
        "Data: Save diagnostics report",
        f"Reader: Brief mode ({'ON' if brief_mode else 'OFF'})",
        "Reader: Run setup wizard",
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
        open_accessible_player(
            speak=speak,
            subtitle_reader_enabled=subtitle_reader_enabled,
            subtitle_duck_enabled=subtitle_duck_enabled,
            ducking_preset=ducking_preset,
            on_toggle_subtitle_reader=on_toggle_subtitle_reader,
            on_toggle_subtitle_duck=on_toggle_subtitle_duck,
            on_set_ducking_preset=on_set_ducking_preset,
            subtitle_status=subtitle_status,
        )
    elif idx == 1:
        open_channel_search(
            state_path=state_path,
            iptv_data_dir=iptv_data_dir,
            reminders_path=reminders_path,
            health_cache_path=health_cache_path,
            hide_dead=hide_dead_channels,
            speak=speak,
        )
    elif idx == 2:
        open_category_browser(
            state_path=state_path,
            iptv_data_dir=iptv_data_dir,
            reminders_path=reminders_path,
            health_cache_path=health_cache_path,
            hide_dead=hide_dead_channels,
            speak=speak,
        )
    elif idx == 3:
        open_profiles_browser(
            state_path=state_path,
            reminders_path=reminders_path,
            health_cache_path=health_cache_path,
            speak=speak,
        )
    elif idx == 4:
        open_favorites_browser(
            state_path=state_path,
            reminders_path=reminders_path,
            health_cache_path=health_cache_path,
            speak=speak,
        )
    elif idx == 5:
        open_recents_browser(
            state_path=state_path,
            reminders_path=reminders_path,
            health_cache_path=health_cache_path,
            speak=speak,
        )
    elif idx == 6:
        open_now_and_next_guide(
            state_path=state_path,
            iptv_data_dir=iptv_data_dir,
            reminders_path=reminders_path,
            health_cache_path=health_cache_path,
            speak=speak,
        )
    elif idx == 7:
        _open_reminders_menu(reminders_path, state_path, speak)
    elif idx == 8:
        open_health_menu(
            iptv_data_dir=iptv_data_dir,
            health_cache_path=health_cache_path,
            hide_dead=hide_dead_channels,
            on_toggle_hide_dead=on_toggle_hide_dead,
            speak=speak,
        )
    elif idx == 9:
        open_addon_manager(speak=speak)
    elif idx == 10:
        speak("Opening file browser to install ZIP", interrupt=True)
        xbmc.executebuiltin("InstallFromZip")
    elif idx == 11:
        _open_media_search(speak)
    elif idx == 12:
        _open_continue_watching(speak)
    elif idx == 13:
        _open_sleep_timer(set_sleep_timer, sleep_remaining_minutes, speak)
    elif idx == 14:
        _open_backup_restore_menu(profile_dir, addon, version, on_backup_restored, speak)
    elif idx == 15:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = os.path.join(profile_dir, f"kodi-access-diagnostics-{stamp}.txt")
        content = build_diagnostics_text(
            version=version,
            backend=active_backend,
            settings_summary=settings_summary or {},
            kodi_log_path=kodi_log_path,
        )
        save_diagnostics_report(dest, content)
        speak("Diagnostics report saved", interrupt=True)
        xbmcgui.Dialog().notification("Kodi Access", os.path.basename(dest), time=4000)
    elif idx == 16 and on_toggle_brief_mode is not None:
        on_toggle_brief_mode()
    elif idx == 17 and on_run_wizard is not None:
        on_run_wizard()
    elif idx == 18:
        on_command("CHECK_UPDATE")
    elif idx == 19:
        on_command("SETTINGS")
    elif idx == 20:
        on_command("STATUS")
    elif idx == 21:
        on_command("RELOAD")
    elif idx == 22:
        on_command("HELP")
