# Kodi Orca Screen Reader (`service.kodi.orca`)

A lightweight, fast, zero-bloat Kodi screen reader add-on for Linux designed to talk directly to **Orca / Linda** over D-Bus (`org.gnome.Orca.Service`), with automatic fallback to **Speech Dispatcher** (`speechd` / `spd-say`) and **eSpeak-NG**.

Built as a clean replacement for the broken/heavy `service.kodi.tts` alpha add-on:
- No `mplayer` or `mpv` slave-mode hacks
- No Google TTS API keys or network dependency
- No `langcodes` crashes on Python 3.14 / empty Kodi locales
- Enabled out of the box (no digging through broken config dialogs)
- Clean shutdown via `xbmc.Monitor.waitForAbort()`

## Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `F12` | Toggle screen reader on / off |
| `Shift+F12` | Repeat last announcement |
| `Alt+F12` | Read extra item details (plot, year, duration, rating, add-on description) |
| `Ctrl+F12` | Open add-on settings |
| `Ctrl+Shift+W` | Announce current window, folder, focused item, and position |
| `Ctrl+Shift+T` | Announce playback state, title, time, and duration |
| `Ctrl+Shift+S` | Interrupt / stop current speech |
| `Ctrl+F1` | Speak shortcut help |

## Backends

1. **Orca / Linda (`orca`)**: Calls `org.gnome.Orca.Service.PresentMessage` and `SpeechAndVerbosityManager.ExecuteCommand("InterruptSpeech")` via PyGObject (`gi.repository.Gio`), with automatic `gdbus` CLI fallback if PyGObject is unavailable inside Kodi.
2. **Speech Dispatcher (`speechd`)**: Uses `speechd.SSIPClient`, falling back to `spd-say`.
3. **eSpeak-NG (`espeak-ng`)**: Direct subprocess fallback with clean kill-on-interrupt.

Default mode is **`auto`**: uses Orca/Linda whenever it is running on the session D-Bus, and only falls back if unreachable.

## Install

```bash
./install.sh --disable-old-tts
```

Pass `--link` for development (symlinks `~/.kodi/addons/service.kodi.orca` to this repository).

Or build an installable ZIP for Kodi's **Install from zip file** menu:

```bash
python3 tools/build_zip.py
# Outputs: dist/service.kodi.orca-1.0.0.zip
```

## Tests

```bash
pytest -q
```
