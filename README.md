Kodi Access

A fast, simple screen reader and accessibility add-on for Kodi on Linux.

Kodi is a free media center app where you can watch movies, shows, and Live TV, and listen to music. Kodi Access makes Kodi easy to use without seeing the screen. It speaks menus, settings, add-ons, pop-ups, and playback updates using your screen reader (Linda or Orca). If neither is running, it automatically switches to Speech Dispatcher or eSpeak-NG so you still get speech.

What Kodi Access Does

- Reads every screen clearly: menus, folders, movies, shows, music, settings, pop-ups, weather, and your position in each list (for example, 3 of 12).
- Reads parent folders and empty folders properly instead of staying silent.
- Reads Add-on Information action buttons clearly (Install, Update, Configure, Disable, Uninstall).
- Gives you a clean Accessible Media Player so background channel lists never talk over your movie or TV show.
- Gives you smooth, gentle audio ducking like macOS VoiceOver: media volume fades down softly while speaking and glides back up afterward, with no harsh jumps.
- Gives you a simple Live TV Channel Finder: search by name, number, category, or airing show; browse by category; save Favorite and Recent channels; and build custom channel lists (for example, Morning News, Music, or Kids).
- Gives you EPG Reminder Alerts: pick an upcoming TV show and get a reminder 5 minutes before it starts with a quick option to switch to that channel.
- Includes a Dead-Stream Health Checker to test your own playlist links and hide offline channels.
- Gives you a flat, easy Accessible Add-on Manager to browse, search, enable, disable, configure, and install add-ons without wrestling with Kodi's crowded screens.
- Includes quick movie and music search, Continue Watching, and a Sleep Timer (15, 30, 45, or 60 minutes).
- Includes an optional Smart Subtitle Reader that reads external SRT or VTT subtitle files aloud during playback.
- Includes Backup and Restore so you can save and bring back your favorites, channel lists, reminders, and settings in one file.
- Automatically prefers Audio Description (AD) audio tracks when a movie or show has one, and announces Audio description enabled.
- Automatically pauses screen reader UI polling on Linux X11 when you switch to another window (like a browser or NvGram), so Kodi never talks over another app or wastes CPU.
- Lets you switch between Brief mode and Verbose mode at any time to hear either short labels or full details and list positions.
- Includes a Now and Next Guide inside the Hub to browse what is airing across your Favorite channels or custom channel lists.
- Automatically marks a Live TV channel offline when it fails to open and offers to play the next channel.
- Includes a simple 3-step Setup Wizard inside the Hub to pick your speech engine, audio ducking level, and Audio Description preference.
- Includes an in-app Diagnostics Report (with passwords and tokens removed) to make troubleshooting easy.
- Includes an optional fast companion skin called Kodi Access Fast (skin.kodiaccess) with zero animations, high-contrast flat lists, no slow background images, and clear spoken labels on every player and dialog button.
- Includes a gentle built-in chime when turning speech on or off or when an update is ready.
- Checks for updates when Kodi opens and shows a clear Yes or No dialog with What's New. It only updates after you press Yes, and Kodi itself never restarts.

Note about Live TV channels

Kodi Access does not include paid TV streams or unauthorized channel links. It works with whatever legal playlist or TV source you add to Kodi yourself.

What You Need

- A Linux computer with Kodi version 20 or 21.
- Linda or Orca running (recommended), or Speech Dispatcher / eSpeak-NG installed.

How to Install

Option 1: Install from the ZIP file (easiest for most people)

1. Go to the Releases page on GitHub:
   https://github.com/swarup-developer/kodi-access/releases/latest
2. Download the newest kodi-access zip file shown there (for example, kodi-access-3.0.0.zip).
3. Open Kodi.
4. Go to Add-ons.
5. Choose Install from zip file.
6. Find and select the downloaded zip file.
7. Wait a moment. You will hear a chime and Screen reader on.

Option 2: Install using the terminal

Copy and paste these three commands one by one:

git clone https://github.com/swarup-developer/kodi-access.git
cd kodi-access
./install.sh --disable-old-tts

The --disable-old-tts option safely turns off the older service.kodi.tts add-on so two screen readers do not talk at the same time.

Optional faster skin (Kodi Access Fast):
To also install the lightweight zero-animation skin, add --with-skin to the install command:
./install.sh --disable-old-tts --with-skin
Then in Kodi open Settings, Interface, Skin, and choose Kodi Access Fast.

After installing, open Kodi. You will hear a chime and Screen reader on.

How to Use Shortcuts

Main menus:
- Control + Shift + H: Open the Kodi Access Hub (all tools in one simple menu).
- Control + Shift + M: Open the Accessible Media Player (play, pause, jump forward or back, audio tracks, subtitles, volume, audio ducking, next or previous channel).
- Control + Shift + G: Search Live TV channels.
- Control + Shift + A: Open the Accessible Add-on Manager.

Screen reader controls:
- F12: Turn the screen reader on or off.
- Shift + F12: Repeat the last thing spoken.
- Alt + F12: Read extra details (add-on info, movie plot, episode info, weather, or setting help).
- Control + F12: Open Kodi Access settings.
- Control + Shift + S: Stop speaking right now.
- Control + Shift + V: Switch between Brief mode and Verbose mode.
- Alt + Shift + Plus or Minus: Make speech faster or slower.

Quick information:
- Control + Shift + W: Read the current screen, folder, and position.
- Control + Shift + P: Read the current folder path.
- Control + Shift + T: Read what is playing, time, remaining time, audio language, and subtitles.
- Control + Shift + D or C: Read the current time and date.
- Control + Shift + B: Read which speech engine is active.
- Control + Shift + I: Read version and status.
- Control + F1: Read the full shortcut list out loud.

Updates and restart:
- Control + Shift + U: Check for updates now.
- Control + Shift + R: Restart just the screen reader without closing Kodi.

How to Change Settings

Press Control + F12 in Kodi, or open Add-ons, then My add-ons, then Services, then Kodi Access, then Configure.

From there you can:
- Choose your speech engine (Auto, Linda / Orca, Speech Dispatcher, or eSpeak-NG).
- Pick your smooth audio ducking level (Off, Subtle 70%, VoiceOver Balanced 45%, or Deep 22%).
- Turn Audio Description track auto-selection on or off.
- Pause screen reader polling when Kodi is not the active window.
- Switch between Brief mode and Verbose mode.
- Turn sound effects on or off.
- Turn Smart Subtitle Reader on or off.
- Hide offline channels in Channel Finder.
- Turn automatic update checks on or off.
- Adjust response speed and what details are read aloud.

Troubleshooting

No speech at all:
Make sure Linda or Orca is running. If you do not use either one, open settings with Control + F12 and switch the speech backend to Speech Dispatcher or eSpeak-NG.

Hearing two voices at once:
Open Add-ons, then My add-ons, then Services, and disable the old service.kodi.tts add-on. Then restart Kodi.

Accidentally turned speech off:
Press F12 once. You will hear the chime and Screen reader on.

Screen reader feels stuck:
Press Control + Shift + R. Only the screen reader restarts; Kodi stays open.

Where to Get Help and Updates

Project page:
https://github.com/swarup-developer/kodi-access

Latest download:
https://github.com/swarup-developer/kodi-access/releases/latest

License

Code is licensed under GPL-2.0-or-later. Bundled sound effects and icon are dedicated to the public domain under CC0-1.0.
