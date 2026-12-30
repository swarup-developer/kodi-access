# Changelog

## v2.0.0
- Fixed focus-vs-button detection across all Kodi screens (File Browser `OK`/`Cancel`/`New folder`, sideblades, and Add-on/Media Info dialogs) so moving to a button never repeats the stale list item.
- Added verified coverage for all Kodi 21 Estuary windows (`osdvideosettings`, `osdaudiosettings`, `osdsubtitlesettings`, `osdcmssettings`, `videobookmarks`, `playerprocessinfo`, `fullscreeninfo`, `pictureinfo`, `pvrguideinfo`, `pvrrecordinginfo`, `favouritesbrowser`, `systeminfo`, `eventlog`, `loginscreen`, `screencalibration`, `weather`, `busydialognocancel`, and all settings sub-windows).
- Fixed `DialogExtendedProgressBar` to use real Estuary control IDs (`30`/`31`/`32`).
- Added ETag caching and persistent `update_state.json` to the auto-updater so Kodi restarts never waste GitHub API quota.
- Refreshed `updater` references during hot reload and added consecutive poll-error protection.
- Added unicode/smart-quote/symbol cleanup and friendly `addons://` path formatting.
- Added shortcuts: `Ctrl+Shift+P` (folder path), `Ctrl+Shift+C` (time & date), `Ctrl+Shift+I` (reader status), and `Ctrl+Shift+R` (restart screen reader without restarting Kodi).
- Added `LICENSE`, `resources/sounds/LICENSE.txt` (CC0-1.0), `CHANGELOG.md`, and GitHub Actions CI.

## v1.2.0
- Fixed parent folder announcements (`ListItem.IsParentFolder`) even when labels are empty or `..`.
- Fixed Add-on Information screen (`Install`, `Update`, `Configure`, `Disable`, `Uninstall` buttons).
- Removed invalid `dialogsettings` window check causing Kodi log errors.
- Added File Browser coverage, empty-list announcements, and delayed busy indicator.
- Added bundled CC0 earcon sounds (`on`, `off`, `update`, `error`) and 256×256 `icon.png`.
- Added GitHub Releases auto-updater with in-process hot reload (no Kodi restart).

## v1.1.0
- Sub-millisecond Orca/Linda D-Bus proxy (`get_name_owner()` + `NO_AUTO_START`).
- 25 ms default poll interval with minimal idle fast path.
- Coalescing latest-wins speech manager.
- Added checkbox/radio normalization, slider announcements, virtual keyboard key reading, watched/broken item states, and seeking status.

## v1.0.0
- Initial Kodi screen reader add-on with Orca/Linda, Speech Dispatcher, and eSpeak-NG backends.
