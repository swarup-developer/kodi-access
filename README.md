# Kodi Orca Screen Reader

A fast, simple screen reader add-on for **Kodi on Linux**. It reads menus, movies, settings, pop-ups, and playback updates out loud using your desktop screen reader (**Orca** or **Linda**).

If Orca or Linda is not running, it automatically falls back to Speech Dispatcher or eSpeak-NG so you still get speech.

## What It Reads

- Menus, folders, movies, shows, music, and your position in each list (for example, `3 of 12`)
- Checked/unchecked settings, watched movies, and broken add-ons
- Pop-up dialogs (Yes/No, OK, Context menu, Power menu, and text boxes)
- On-screen keyboard typing, password dots, and the key you are highlighting
- Sliders, toast notifications, and loading/scanning progress
- Playing, paused, stopped, seeking time, and volume/mute changes

## What You Need

- Linux with **Kodi** (v20 or v21)
- **Orca** or **Linda** running (recommended), or `speech-dispatcher` / `espeak-ng`

No API keys, no internet connection, and no extra media players (`mplayer`/`mpv`) needed.

## How to Install

### Option 1: From a ZIP file (easiest)

Once a release ZIP is available, download it and do this in Kodi:

1. Open **Kodi** → **Add-ons** → **Install from zip file**.
2. Choose the downloaded `service.kodi.orca-*.zip` file.
3. Wait a second — you should hear *"Kodi Orca Reader ready"*.

### Option 2: Using the installer script

```bash
git clone https://github.com/swarup-developer/kodi-orca-reader.git
cd kodi-orca-reader
./install.sh --disable-old-tts
```

The `--disable-old-tts` flag safely turns off the older `service.kodi.tts` add-on so the two don't clash.

## Keyboard Shortcuts

| Keys | What It Does |
|---|---|
| `F12` | Turn screen reader on or off |
| `Shift + F12` | Repeat the last thing spoken |
| `Alt + F12` | Read extra details (plot, year, length, episode info) |
| `Ctrl + F12` | Open add-on settings |
| `Ctrl + Shift + W` | Read the current screen, folder, and position |
| `Ctrl + Shift + T` | Read what is playing and the time |
| `Ctrl + Shift + S` | Stop speaking right now |
| `Ctrl + F1` | Read this shortcut list out loud |

## Changing Settings

Press **`Ctrl + F12`** in Kodi (or go to **Add-ons → My add-ons → Services → Kodi Orca Screen Reader → Configure**).

From there you can:
- Switch speech engine (**Auto**, **Orca / Linda**, **Speech Dispatcher**, or **eSpeak-NG**)
- Turn individual announcements on or off (list count, watched state, notifications, progress, seeking, keyboard keys)
- Adjust response speed and speech rate

## Troubleshooting

- **No speech at all?** Make sure Orca or Linda is running, or switch **Speech backend** to **Speech Dispatcher** or **eSpeak-NG** in settings.
- **Hearing two voices?** Disable the old `service.kodi.tts` add-on in **Add-ons → My add-ons → Services** and restart Kodi.
- **Want to test without installing the old way?** Open Kodi → press `F12` once to make sure speech isn't toggled off.

## For Developers

```bash
# Run tests
pytest -q

# Build an installable ZIP later
python3 tools/build_zip.py
```

## License

GPL-2.0-or-later
