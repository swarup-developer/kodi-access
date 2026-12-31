# What's New & Changelog

All notable changes to **Kodi Access (`service.kodi.orca`)** are documented here.
Version numbers are sourced dynamically from `service.kodi.orca/addon.xml`.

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
