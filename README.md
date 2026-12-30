# Kodi Orca Screen Reader (`service.kodi.orca`)

An ultra-fast, zero-bloat Kodi screen reader add-on for Linux designed to talk directly to **Orca / Linda** over D-Bus (`org.gnome.Orca.Service`), with automatic fallback to **Speech Dispatcher** (`speechd` / `spd-say`) and **eSpeak-NG**.

## Performance

- **Sub-millisecond D-Bus IPC:** Uses persistent `Gio.DBusProxy` objects with `NO_AUTO_START` and local `get_name_owner()` tracking (~0.015 ms availability check, ~0.21 ms round-trip on Linux).
- **25 ms default poll interval** with a minimal idle fast path (5 string reads + 1 combined visibility gate).
- **Zero-backlog coalescing speech worker:** Rapidly holding arrow keys keeps only the freshest focus utterance while preserving non-interrupting notifications.
- **No external bloat:** No `mplayer`, no `mpv` slave hacks, no API keys, no `langcodes`, and clean shutdown via `xbmc.Monitor.waitForAbort()`.

## Features

- Windows, menus, list items, secondary labels, and `X of Y` positions
- Add-on status / broken indicator and video watched state (`PlayCount`)
- Checkbox / radio button normalization (`(•)`, `(*)`, `[X]` → `checked`, `( )`, `[ ]` → `unchecked`)
- Dialog headings & body messages (Yes/No, OK, Text Viewer, Context Menu, Select, Power Menu, Settings)
- Slider dialog headings and live value updates
- Virtual keyboard typing echo, masked password echo, focused key reading, and numeric input
- Toast notifications (non-interrupting) and throttled progress dialog percentages
- Playback state (`Playing` / `Paused` / `Stopped`), seeking time, and volume/mute announcements
- Extra item details (`Alt+F12`): plot, TV show season/episode, year, duration, genre, rating, artist/album, file size, date, and add-on metadata

## Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `F12` | Toggle screen reader on / off |
| `Shift+F12` | Repeat last announcement |
| `Alt+F12` | Read extra item details |
| `Ctrl+F12` | Open add-on settings |
| `Ctrl+Shift+W` | Announce current window, folder, and position |
| `Ctrl+Shift+T` | Announce playback state, title, time, and duration |
| `Ctrl+Shift+S` | Stop / interrupt speech |
| `Ctrl+F1` | Speak shortcut help |

## Install

```bash
git clone https://github.com/swarup-developer/kodi-orca-reader.git
cd kodi-orca-reader
./install.sh --disable-old-tts
```

Pass `--link` for development (symlinks `~/.kodi/addons/service.kodi.orca` to this repository).

Or download the release ZIP (`service.kodi.orca-1.1.0.zip`) or build it locally:

```bash
python3 tools/build_zip.py
# Outputs: dist/service.kodi.orca-1.1.0.zip
```

## Tests

```bash
pytest -q
```
