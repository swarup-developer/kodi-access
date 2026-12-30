# Kodi Orca Screen Reader

A fast, simple screen reader add-on for **Kodi on Linux**. It reads menus, add-ons, movies, settings, pop-ups, weather, and playback updates out loud using your desktop screen reader (**Orca** or **Linda**).

If Orca or Linda is not running, it automatically falls back to Speech Dispatcher or eSpeak-NG so you still get speech.

## What It Reads

- Menus, folders, movies, shows, music, and your position in each list (for example, `3 of 12`)
- **Parent folder** rows (including in Add-ons and File Browser) and empty folders
- **Add-on Information** screen (name, version, status, and buttons like **Install**, **Update**, **Configure**, **Disable**, **Uninstall**)
- **File Browser** (when installing from a ZIP file), including `OK`, `Cancel`, and `New folder` buttons plus clear `folder` hints
- Checked/unchecked settings, watched movies, and broken add-ons
- Pop-up dialogs (Yes/No, OK, Context menu, Power menu, Movie/Music/Picture/TV Guide Info, and text boxes)
- On-screen keyboard typing, password dots, and the key you are highlighting
- Video/Audio/Subtitle OSD settings, Bookmarks, Player info, System info, and Weather
- Sliders, toast notifications, loading/scanning progress, and busy spinners
- Playing, paused, stopped, seeking time, and volume/mute changes
- Gentle built-in **CC0 sound cues** when turning the screen reader on, off, or updating

## Automatic Updates (No Kodi Restart!)

When a new release is published, the add-on checks quietly in the background, downloads the update safely, pauses the screen reader for a moment, and starts the new version automatically — **Kodi itself never restarts**.

You can also press **`Ctrl + Shift + U`** anytime to check right away, or **`Ctrl + Shift + R`** to restart just the screen reader without closing Kodi.

## What You Need

- Linux with **Kodi** (v20 or v21)
- **Orca** or **Linda** running (recommended), or `speech-dispatcher` / `espeak-ng`

No API keys, no internet needed for speech, and no extra media players (`mplayer`/`mpv`).

## How to Install

### Option 1: From a ZIP file (easiest)

Once a release ZIP is available, download it and do this in Kodi:

1. Open **Kodi** → **Add-ons** → **Install from zip file**.
2. Choose the downloaded `service.kodi.orca-*.zip` file.
3. Wait a second — you will hear a chime and *"Kodi Orca Reader ready"*.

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
| `Alt + F12` | Read extra details (add-on info, plot, year, length, episode, weather) |
| `Ctrl + F12` | Open add-on settings |
| `Ctrl + Shift + W` | Read the current screen, folder, and position |
| `Ctrl + Shift + P` | Read the current folder path |
| `Ctrl + Shift + T` | Read what is playing and the time |
| `Ctrl + Shift + D` / `C` | Read the current time and date |
| `Ctrl + Shift + B` | Read the active speech backend |
| `Ctrl + Shift + I` | Read add-on version and active speech engine |
| `Alt + Shift + + / -` | Increase or decrease speech rate |
| `Ctrl + Shift + S` | Stop speaking right now |
| `Ctrl + Shift + U` | Check for updates now |
| `Ctrl + Shift + R` | Restart just the screen reader (keeps Kodi open) |
| `Ctrl + F1` | Read this shortcut list out loud |

## Changing Settings

Press **`Ctrl + F12`** in Kodi (or go to **Add-ons → My add-ons → Services → Kodi Orca Screen Reader → Configure**).

From there you can:
- Switch speech engine (**Auto**, **Orca / Linda**, **Speech Dispatcher**, or **eSpeak-NG**)
- Turn sound effects on or off
- Turn individual announcements on or off (list count, folders, watched state, notifications, progress, seeking, keyboard keys)
- Turn automatic updates on or off, or change how often it checks
- Adjust response speed and speech rate

## Troubleshooting

- **No speech at all?** Make sure Orca or Linda is running, or switch **Speech backend** to **Speech Dispatcher** or **eSpeak-NG** in settings.
- **Hearing two voices?** Disable the old `service.kodi.tts` add-on in **Add-ons → My add-ons → Services** and restart Kodi.
- **Accidentally turned off?** Press `F12` once — you'll hear the ascending chime and *"Screen reader on"*.
- **Screen reader acting stuck?** Press `Ctrl + Shift + R` to restart just the screen reader without closing Kodi.

## For Developers

```bash
# Run tests
pytest -q

# Build an installable ZIP when ready for release
python3 tools/build_zip.py
```

## License

Code: GPL-2.0-or-later ([LICENSE](LICENSE)). Bundled earcon sound files (`resources/sounds/*.wav`) and icon (`icon.png`): CC0-1.0 (Public Domain).
