"""Non-blocking earcon sound player for screen reader on/off/update cues.

All bundled WAV files in ``resources/sounds/`` are original CC0 / public-domain
audio cues. Inside Kodi playback uses ``xbmc.playSFX`` (instant, non-blocking,
and independent of media playback). Outside Kodi it falls back to PipeWire /
PulseAudio / ALSA CLI players if available.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess

LOGGER = logging.getLogger("kodi_orca.sounds")

SOUND_FILES = {
    "on": "reader_on.wav",
    "off": "reader_off.wav",
    "update": "update_ready.wav",
    "error": "error.wav",
}


class SoundPlayer:
    """Plays short UI earcon sounds without blocking speech or navigation."""

    def __init__(self, addon_path: str, *, enabled: bool = True) -> None:
        self._sounds_dir = os.path.realpath(os.path.join(addon_path, "resources", "sounds"))
        self.enabled = enabled
        self._fallback_cmd: str | None = (
            shutil.which("pw-play")
            or shutil.which("paplay")
            or shutil.which("aplay")
        )

    def path_for(self, cue: str) -> str | None:
        filename = SOUND_FILES.get(cue)
        if not filename:
            return None
        path = os.path.realpath(os.path.join(self._sounds_dir, filename))
        if not path.startswith(self._sounds_dir + os.sep):
            return None
        return path if os.path.isfile(path) else None

    def play(self, cue: str) -> bool:
        if not self.enabled:
            return False
        path = self.path_for(cue)
        if not path:
            return False

        # Prefer Kodi's built-in non-blocking SFX mixer when running in Kodi
        try:
            import xbmc  # type: ignore[import-not-found]

            xbmc.playSFX(path)
            return True
        except Exception:
            pass

        if self._fallback_cmd:
            try:
                subprocess.Popen(
                    [self._fallback_cmd, "--", path],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except Exception as exc:
                LOGGER.debug("Fallback sound playback failed: %s", exc)
        return False
