# Kodi Access

A fast, complete accessibility suite for **Kodi on Linux**. It reads everything in Kodi out loud using **Orca** or **Linda** (with automatic fallback to Speech Dispatcher or eSpeak-NG) and adds simple, keyboard-friendly tools that make Kodi genuinely easy to use.

## What's Inside

- **Accessible Media Player (`Ctrl + Shift + M`):** Fullscreen playback no longer reads background channel lists, Estuary OSD icon buttons are cleanly named, and you get one-key Audio/Subtitle pickers, ±10s/±30s/±5m seek, volume presets, channel zapping, and Smart Subtitle Reader controls.
- **Kodi Access Hub (`Ctrl + Shift + H` or from Add-ons):** One clean menu for Live TV, Add-ons, Movies & Music, Playback Controls, Sleep Timer, Backup & Restore, and Reader Settings.
- **Accessible Live TV Channel Finder (`Ctrl + Shift + G`):** Search your configured channels by name, number, category, or airing show; filter by category; save **Favorites**, **Recents**, and custom **Quick Channel Zapping Profiles** (*Morning News*, *Music*, *Kids*); set **EPG Reminder Alerts** (5-minute heads-up + one-key switch); and run the **Dead-Stream Health Checker** to hide offline channels. *(Uses your own authorized PVR/M3U playlist — no unauthorized streams are bundled.)*
- **VoiceOver-Style Audio Ducking:** Silky smooth fade down (~120 ms) while speaking and gentle swell back up (~420 ms) with zero harsh jumps or volume pumping, configurable presets (*Off*, *Subtle 70%*, *VoiceOver Balanced 45%*, *Deep 22%*).
- **Smart Subtitle Reader (optional):** Speaks external `.srt`/`.vtt` subtitles in sync with playback using the same smooth audio ducking engine.
- **Backup & Restore:** Export/import Favorites, Recents, zapping profiles, reminders, health cache, and settings in one JSON file.
- **Accessible Add-on Manager (`Ctrl + Shift + A`):** Browse, search, enable/disable, open, configure, view details, install from ZIP, open repositories, and check for add-on updates through flat, spoken menus.
- **Media Search & Continue Watching:** Find movies and songs quickly and resume unfinished videos in one click.
- **Now Playing Controls & Sleep Timer:** Jump ±30s / ±5m, switch audio/subtitle tracks, or set a 15–60 minute Sleep Timer with a 1-minute warning.
- **Full Screen Reader:** Windows, menus, parent folders, empty folders, Add-on Info buttons, File Browser, dialogs, OSD settings, PVR/Live TV, Weather, sliders, notifications, progress, seeking, volume, and virtual keyboard.
- **CC0 Sound Cues & Auto-Updates:** Gentle on/off/update chimes and automatic startup updates with spoken *What's New* — restarts only the screen reader, never Kodi itself.

## What You Need

- Linux with **Kodi** (v20 or v21)
- **Orca** or **Linda** running (recommended), or `speech-dispatcher` / `espeak-ng`

## How to Install

### Option 1: From a ZIP file (easiest)

1. Download the latest `kodi-access-*.zip` from the Releases page.
2. Open **Kodi** → **Add-ons** → **Install from zip file**.
3. Choose the downloaded ZIP — you will hear a chime and *"Screen reader on"*.

### Option 2: Using the installer script

```bash
git clone https://github.com/swarup-developer/kodi-access.git
cd kodi-access
./install.sh --disable-old-tts
```

## Keyboard Shortcuts

| Keys | What It Does |
|---|---|
| `Ctrl + Shift + H` | Open **Kodi Access Hub** |
| `Ctrl + Shift + M` | Open **Accessible Media Player** |
| `Ctrl + Shift + G` | Search Live TV channels |
| `Ctrl + Shift + A` | Open Accessible Add-on Manager |
| `F12` | Turn screen reader on or off |
| `Shift + F12` | Repeat the last thing spoken |
| `Alt + F12` | Read extra details (add-on info, plot, episode, weather) |
| `Ctrl + F12` | Open add-on settings |
| `Ctrl + Shift + W` | Read the current screen, folder, and position |
| `Ctrl + Shift + P` | Read the current folder path |
| `Ctrl + Shift + T` | Read what is playing, time, audio & subtitles |
| `Ctrl + Shift + D` / `C` | Read the current time and date |
| `Ctrl + Shift + B` | Read the active speech backend |
| `Ctrl + Shift + I` | Read version and reader status |
| `Alt + Shift + + / -` | Increase or decrease speech rate |
| `Ctrl + Shift + S` | Stop speaking right now |
| `Ctrl + Shift + U` | Check for updates now |
| `Ctrl + Shift + R` | Restart just the screen reader |
| `Ctrl + F1` | Read this shortcut list out loud |

## For Developers

```bash
pytest -q
python3 tools/build_zip.py
```

## License

Code: GPL-2.0-or-later ([LICENSE](LICENSE)). Bundled earcon sound files (`resources/sounds/*.wav`) and icon (`icon.png`): CC0-1.0 (Public Domain).
