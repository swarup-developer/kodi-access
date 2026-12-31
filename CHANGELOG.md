# What's New & Changelog

All notable changes to **Kodi Access (`service.kodi.orca`)** are documented here.
Version numbers are sourced dynamically from `service.kodi.orca/addon.xml`.

---

## v3.0.0 — 2026-12-31

### What's New
- **Audio Description (AD) Track Auto-Prefer:** Automatically selects an audio track tagged as Audio Description, Descriptive, AD, or Visually Impaired when a movie or show has one, and announces `"Audio description enabled"`. Configurable in Settings and the Setup Wizard.
- **Smart Focus Sync for External Windows:** On Linux X11, automatically pauses Kodi UI polling when Kodi loses desktop window focus (for example, when you Alt+Tab to a browser or NvGram) so Kodi never burns CPU or talks over another app, and resumes instantly when you switch back. Gracefully stays active on Wayland or when `xprop` is unavailable.
- **Brief vs. Verbose Speech Mode (`Ctrl+Shift+V`):** Toggle between crisp, minimal labels and full folder/state/position announcements from anywhere or inside the Access Hub.
- **Now & Next Full TV Guide Reader:** Browse what is airing right now across your Favorite channels or any custom Quick Zapping Profile inside the Hub with live EPG enrichment.
- **Auto-Mark Offline Stream + Play Next:** When a Live TV channel fails to start in Channel Finder, it is automatically marked offline in the health cache and Kodi Access offers a Yes/No prompt to jump straight to the next channel.
- **3-Step Setup Wizard:** Interactive spoken setup inside the Access Hub (`Reader: Run setup wizard`) to pick your speech engine, smooth audio ducking preset, and Audio Description preference.
- **In-App Diagnostics Report:** Save a redacted troubleshooting report (version, backend, platform, settings, and relevant Kodi log lines with tokens/passwords stripped) directly from the Hub (`Data: Save diagnostics report`).
- **Companion Lightweight Skin (`skin.kodiaccess` — "Kodi Access Fast"):** Optional zero-animation, high-contrast, flat-list Kodi 21 skin designed specifically for screen readers and keyboard speed. Strips away animations, background fanart, image/logo storms, and blur textures (uses only two 1×1 solid color textures and Kodi's built-in `arial.ttf`), adds real spoken `<label>` text to every `VideoOSD` and `MusicOSD` button, and covers all core Kodi 21 windows and dialogs.

---

## v2.4.0 — 2026-12-31

### What's New
- **VoiceOver-Style Smooth Audio Ducking:** Replaced abrupt volume drops with a dedicated raised-cosine fading engine — smooth ~120 ms fade down, intelligent utterance-length hold with zero volume pumping during rapid navigation, and silky ~420 ms swell back up.
- **Presets in Hub & Settings:** Choose **Off**, **Subtle (70%)**, **VoiceOver Balanced (45%)**, or **Deep (22%)** right inside **Accessible Media Player (`Ctrl+Shift+M`)** or Settings.
- **Respects Manual Volume & Playback State:** Only ducks while media is actively playing and unmuted, never snaps back if you adjust volume manually while ducked, and cleanly restores volume on exit or hot reload.

---

## v2.3.0 — 2026-12-31

### What's New
- **Yes/No Update Confirmation Dialog:** Updates no longer install and disappear before you can read them. When a new version is found, a persistent dialog shows the current version, new version, and full *What's New* summary, and only downloads/installs after you press **Yes** (or skips that version if you press **No**).
- **Full Linda (`getlinda/linda`) D-Bus Compatibility:** Directly matches Linda's `speakService.py` by supporting both `org.gnome.Orca.Service` (`PresentMessage` + `SpeechAndVerbosityManager.InterruptSpeech`) and `org.gnome.Orca1.Service` (`SpeakMessage` + `SpeechManager.InterruptSpeech`), respecting Linda's `10,000`-character message limit, and never calling `Quit`.
- **Clean Speech Wording:** Startup now announces simply **"Screen reader on"** instead of saying "Orca" or "Kodi Access ready", and status/help/backend announcements refer to **Linda** / **Screen reader** cleanly.

---

## v2.2.0 — 2026-12-31

### What's New
- **Fixed Media Player Accessibility & Fullscreen Focus:** Suppresses stale background channel/list reading during fullscreen playback (`fullscreenvideo`, `fullscreenlivetv`, `fullscreenradio`, `visualisation`) and maps every empty-label Kodi 21 Estuary `VideoOSD` / `MusicOSD` icon button to crisp spoken labels (`Play or Pause`, `Stop`, `Subtitles`, `Channels`, `TV Guide`, `Seek bar`, etc.).
- **Dedicated Accessible Media Player (`Ctrl+Shift+M`):** Clean, spoken playback interface with real Audio & Subtitle track pickers, ±10s/±30s/±5m seek, live volume presets & mute, Live TV channel up/down, and Smart Subtitle Reader controls.
- **EPG Reminder Alerts:** Schedule reminders for upcoming Live TV programs directly from Channel Finder; announces 5 minutes before start with a one-key *Switch now* prompt.
- **Dead-Stream Health Checker:** Quietly tests HTTP/HTTPS streams with bounded concurrency and SSRF guards (blocks loopback/link-local targets), caches results, and lets you hide offline/broken channels in Channel Finder.
- **Quick Channel Zapping Profiles:** Create, manage, and browse custom named channel lists (e.g., *Morning News*, *Music*, *Kids*) right inside the Hub.
- **Smart Subtitle Reader with Volume Ducking:** Optional mode that reads external `.srt`/`.vtt` subtitles synced to playback and gently ducks media volume while speaking (restoring volume automatically afterward).
- **Backup & Restore:** Export and restore all Favorites, Recents, zapping profiles, EPG reminders, health cache, and settings in a single validated JSON file.

---

## v2.1.0 — 2026-12-31

### What's New
- **Interactive Kodi Access Hub (`Ctrl+Shift+H` or Add-ons menu):** One fast, fully spoken command palette bringing together Live TV, Add-on Manager, Media Search, Continue Watching, Now Playing Controls, Sleep Timer, and Screen Reader tools.
- **Accessible Live TV Channel Finder & Category Filter (`Ctrl+Shift+G`):** Search channels instantly by name, number, category, or currently airing program; browse cleanly by category with channel counts; save Favorite and Recent channels; and view Now & Next EPG details. Works with your own configured Kodi PVR source (and local `pvr.iptvsimple` M3U cache fallback).
- **Accessible Add-on Manager (`Ctrl+Shift+A`):** Flat, keyboard-first add-on browser to search, filter by category, enable/disable, open, configure, inspect details, jump straight to *Install from ZIP*, browse repositories, and check for add-on updates.
- **Media Search, Continue Watching, Now Playing & Sleep Timer:** Search movies and music via JSON-RPC, resume unfinished movies/episodes in one click, jump ±30s/±5m or switch audio/subtitle tracks, and set a 15–60 minute Sleep Timer with a 1-minute warning.
- **Log Fix:** Removed invalid `pvrrecordingsettings` window lookup seen in Kodi 21 logs.

---

## v2.0.0 — 2026-12-31

### What's New
- **Startup Auto-Update with Spoken What's New:** Checks for updates automatically when Kodi opens (using `ETag` caching), reads a concise summary of what changed, verifies SHA-256 integrity, installs safely, and hot-reloads the screen reader **without restarting Kodi**. Stays silent when already up to date.
- **Dynamic Versioning & Auto-Release Pipeline:** Single source of truth in `addon.xml` (`get_version()`), paired with a GitHub Actions workflow that builds `kodi-access-<version>.zip` and publishes release notes automatically on push to `main`.
- **Smart Focus vs. Button Detection:** Moving to action buttons (`OK`, `Cancel`, `New folder` in File Browser, sideblade buttons like `Sort by`, or Add-on/Media Info actions) now reads the button itself instead of repeating stale list items.
- **Complete Kodi 21 Estuary Coverage:** Verified support across all major screens and dialogs, including Add-on Browser, Add-on Info, File Browser, OSD settings (`Video`, `Audio`, `Subtitle`, `Color`), Bookmarks, Player Info, PVR Channels/EPG, Weather, System Info, Event Log, Login, Screen Calibration, and Busy/Extended Progress dialogs (`30`/`31`/`32`).
- **New Keyboard Shortcuts:** Added `Ctrl+Shift+P` (folder path), `Ctrl+Shift+D`/`C` (time & date), `Ctrl+Shift+B` (active speech backend), `Ctrl+Shift+I` (status & version), `Alt+Shift++`/`-` (live speech rate), and `Ctrl+Shift+R` (restart just the screen reader).
- **Rich Media, PVR & Speech Polish:** Playback status now announces remaining time, audio language, and active subtitles; PVR lists announce channel number, program, and time range; virtual keyboard preserves trailing spaces and punctuation; smart unicode/symbol cleanup and friendly `addons://` path names.
- **Security Hardening:** HTTPS-only GitHub allowlist with redirect blocking, size/entry-count limits against zip bombs, member-by-member ZIP extraction rejecting symlinks/special files/traversal, DTD/ENTITY XML guards, SHA-256 verification, downgrade blocking, and atomic `0600`/`0644` file writes.
- **Quality & Documentation:** Added `important=True` protected speech queue, active-backend-only `stop()`, `punctuation` / `speak_pvr_details` / `speak_setting_help` settings wiring, GPL-2.0-or-later `LICENSE`, CC0-1.0 asset license, non-technical `README.md`, CI workflow, and **52 passing unit/security tests**.

---

## v1.2.0 — 2026-12-30

### What's New
- Fixed parent folder announcements (`ListItem.IsParentFolder`) across Add-ons, Files, and media lists, including rows with empty labels or `..`.
- Fixed Add-on Information screen so `Install`, `Update`, `Configure`, `Disable`, `Enable`, and `Uninstall` buttons are read properly.
- Removed the invalid `dialogsettings` window check that caused Kodi log errors.
- Added File Browser heading/path coverage, empty-list announcements, and delayed `"Working"` busy indicator.
- Added bundled CC0-1.0 sound cues (`reader_on.wav`, `reader_off.wav`, `update_ready.wav`, `error.wav`) and a 256×256 add-on icon (`icon.png`).
- Added initial GitHub Releases auto-updater with in-process hot reload.

---

## v1.1.0 — 2026-12-30

### What's New
- Switched to persistent `Gio.DBusProxy` with `NO_AUTO_START` and local `get_name_owner()` tracking (~0.21 ms round-trip to Orca/Linda).
- Lowered default poll interval to `25 ms` with a minimal idle fast path.
- Added a coalescing latest-wins speech queue so rapid navigation stays responsive.
- Added checkbox/radio normalization, slider announcements, virtual keyboard key navigation, watched/broken item states, and seeking time announcements.

---

## v1.0.0 — 2026-12-30

### What's New
- Initial release of Kodi Access (`service.kodi.orca`).
- Direct **Orca / Linda** D-Bus integration (`org.gnome.Orca.Service`) with automatic **Speech Dispatcher** (`speechd` / `spd-say`) and **eSpeak-NG** fallbacks.
- Kodi window, menu, list item, dialog, notification, progress, volume, and playback announcements.
- Installer script (`install.sh --disable-old-tts`) and ZIP packager (`tools/build_zip.py`).
