"""macOS VoiceOver-style smooth audio ducking engine for Kodi Access.

Key differences from abrupt screen-reader ducking:
- Smooth raised-cosine fade down (attack ~120 ms) instead of an instant drop.
- Gentle slower cosine fade back up (release ~420 ms) after speech ends.
- Intelligent utterance-length hold + debounce so rapid navigation or
  back-to-back subtitle cues stay smoothly ducked with zero volume pumping.
- Detects and respects manual user volume changes while ducked instead of
  snapping the user's volume back.
- Only ducks while media is actively playing and unmuted.
- Runs on a dedicated low-overhead daemon thread so speech latency stays zero.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Callable

from kodi_rpc import call_jsonrpc

LOGGER = logging.getLogger("kodi_orca.ducking")

# Named presets mapping to target ducked volume percentage of original volume
DUCK_PRESETS: dict[str, int] = {
    "off": 100,
    "subtle": 70,     # Gentle dip for music/podcasts
    "balanced": 45,   # VoiceOver-style default
    "deep": 22,       # Strong attenuation for dense dialogue/movies
}

_MIN_VOLUME = 8
_ATTACK_STEPS = 8
_RELEASE_STEPS = 14
_DEFAULT_ATTACK_SEC = 0.12
_DEFAULT_RELEASE_SEC = 0.42
_DEFAULT_HOLD_PAD_SEC = 0.45
_MIN_HOLD_SEC = 0.70
_MAX_HOLD_SEC = 7.5


def cosine_curve(start: float, end: float, steps: int) -> list[int]:
    """Generate a smooth raised-cosine ease-in-out volume ramp from start -> end."""
    if steps <= 0:
        return [int(round(end))]
    values: list[int] = []
    for i in range(1, steps + 1):
        t = i / steps
        eased = 0.5 - 0.5 * math.cos(math.pi * t)
        val = int(round(start + (end - start) * eased))
        if not values or val != values[-1]:
            values.append(val)
    if not values or values[-1] != int(round(end)):
        values.append(int(round(end)))
    return values


def estimate_speech_duration(text: str, *, speech_rate: int = 0) -> float:
    """Estimate utterance duration in seconds, scaled by speech rate (-100..100)."""
    words = max(1, len((text or "").split()))
    # Baseline ~2.9 words/sec at rate 0; faster rate shortens hold proportionally
    rate_factor = max(0.55, min(2.0, 1.0 + (speech_rate / 140.0)))
    raw = words / (2.9 * rate_factor)
    return max(_MIN_HOLD_SEC, min(_MAX_HOLD_SEC, raw + _DEFAULT_HOLD_PAD_SEC))


class AudioDucker:
    """Thread-safe smooth audio ducker driving Kodi's Application.SetVolume."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        preset: str = "balanced",
        attack_sec: float = _DEFAULT_ATTACK_SEC,
        release_sec: float = _DEFAULT_RELEASE_SEC,
        speech_rate: int = 0,
        executor: Callable[[str], str] | None = None,
        is_playing_fn: Callable[[], bool] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        self._executor = executor
        self._is_playing_fn = is_playing_fn
        self._clock = clock
        self._sleep_fn = sleep_fn
        self._attack_sec = max(0.04, attack_sec)
        self._release_sec = max(0.08, release_sec)

        self._cond = threading.Condition()
        self._closing = False
        self._enabled = bool(enabled) and preset in DUCK_PRESETS and preset != "off"
        self._preset = preset if preset in DUCK_PRESETS else "balanced"
        self._speech_rate = int(speech_rate)

        self._hold_until = 0.0
        self._ducked = False
        self._original_volume: int | None = None
        self._last_written_volume: int | None = None
        self._current_volume: int | None = None

        self._worker = threading.Thread(
            target=self._run_loop,
            name="kodi-access-ducker",
            daemon=True,
        )
        self._worker.start()

    @property
    def enabled(self) -> bool:
        with self._cond:
            return self._enabled

    @property
    def preset(self) -> str:
        with self._cond:
            return self._preset

    @property
    def is_ducked(self) -> bool:
        with self._cond:
            return self._ducked

    @property
    def duck_percent(self) -> int:
        with self._cond:
            return DUCK_PRESETS.get(self._preset, 45)

    def configure(self, *, enabled: bool, preset: str, speech_rate: int = 0) -> None:
        norm = preset if preset in DUCK_PRESETS else "balanced"
        with self._cond:
            self._preset = norm
            self._enabled = bool(enabled) and norm != "off"
            self._speech_rate = int(speech_rate)
            if not self._enabled:
                self._hold_until = 0.0
            self._cond.notify_all()

    def notify_speech(self, text: str, *, duration_sec: float | None = None) -> None:
        """Signal that speech started; ducks smoothly and extends the hold window."""
        if not text or not text.strip():
            return
        with self._cond:
            if not self._enabled or self._closing:
                return
            dur = (
                float(duration_sec)
                if duration_sec is not None
                else estimate_speech_duration(text, speech_rate=self._speech_rate)
            )
            target_until = self._clock() + max(0.25, dur)
            if target_until > self._hold_until:
                self._hold_until = target_until
            self._cond.notify_all()

    def release_now(self) -> None:
        """Release ducking promptly (e.g., when user presses Stop Speech)."""
        with self._cond:
            self._hold_until = 0.0
            self._cond.notify_all()

    def _is_media_playing(self) -> bool:
        if self._is_playing_fn is not None:
            try:
                return bool(self._is_playing_fn())
            except Exception:
                return False
        try:
            import xbmc  # type: ignore[import-not-found]

            return bool(
                xbmc.getCondVisibility("Player.HasMedia")
                and not xbmc.getCondVisibility("Player.Paused")
            )
        except Exception:
            return False

    def _get_volume_and_mute(self) -> tuple[int | None, bool]:
        res = call_jsonrpc(
            "Application.GetProperties",
            {"properties": ["volume", "muted"]},
            executor=self._executor,
        )
        if not res:
            return None, False
        vol = res.get("volume")
        muted = bool(res.get("muted", False))
        return (int(vol) if isinstance(vol, (int, float)) else None), muted

    def _set_volume(self, volume: int) -> bool:
        clamped = max(0, min(100, int(volume)))
        res = call_jsonrpc(
            "Application.SetVolume",
            {"volume": clamped},
            executor=self._executor,
        )
        if res is not None:
            self._last_written_volume = clamped
            self._current_volume = clamped
            return True
        return False

    def _pause(self, seconds: float) -> bool:
        """Sleep up to ``seconds``, waking early if notified. Returns True if interrupted."""
        if self._sleep_fn is not None:
            self._sleep_fn(seconds)
            return False
        with self._cond:
            self._cond.wait(timeout=max(0.0, seconds))
            return self._closing

    def _user_changed_volume(self, live_vol: int) -> bool:
        if self._last_written_volume is None:
            return False
        return abs(live_vol - self._last_written_volume) > 2

    def _duck_down(self) -> None:
        if not self._is_media_playing():
            return
        vol, muted = self._get_volume_and_mute()
        if vol is None or muted or vol <= _MIN_VOLUME + 4:
            return
        pct = self.duck_percent
        target = max(_MIN_VOLUME, int(round(vol * pct / 100.0)))
        if target >= vol:
            return

        ramp = cosine_curve(vol, target, _ATTACK_STEPS)
        step_delay = self._attack_sec / max(1, len(ramp))
        started = False
        for step_vol in ramp:
            with self._cond:
                if self._closing or not self._enabled:
                    break
            if not self._set_volume(step_vol):
                break
            if not started:
                started = True
                with self._cond:
                    self._original_volume = vol
                    self._current_volume = step_vol
                    self._ducked = True
            if self._pause(step_delay):
                break

    def _fade_up(self) -> None:
        with self._cond:
            if not self._ducked or self._original_volume is None:
                self._ducked = False
                self._original_volume = None
                self._last_written_volume = None
                return
            orig = self._original_volume

        live_vol, muted = self._get_volume_and_mute()
        # If the user manually changed volume while ducked, respect their new choice!
        if live_vol is not None and self._user_changed_volume(live_vol):
            LOGGER.debug("User adjusted volume during ducking (%s); preserving", live_vol)
            with self._cond:
                self._ducked = False
                self._original_volume = None
                self._last_written_volume = None
            return

        if muted or live_vol is None or live_vol >= orig:
            with self._cond:
                self._ducked = False
                self._original_volume = None
                self._last_written_volume = None
            return

        ramp = cosine_curve(live_vol, orig, _RELEASE_STEPS)
        step_delay = self._release_sec / max(1, len(ramp))
        for step_vol in ramp:
            with self._cond:
                if self._closing:
                    break
                # If new speech started mid-swell, stop restoring and stay ducked!
                if self._enabled and self._clock() < self._hold_until:
                    self._duck_down_from(step_vol, orig)
                    return
            self._set_volume(step_vol)
            self._pause(step_delay)

        with self._cond:
            self._ducked = False
            self._original_volume = None
            self._last_written_volume = None

    def _duck_down_from(self, start_vol: int, original_vol: int) -> None:
        pct = self.duck_percent
        target = max(_MIN_VOLUME, int(round(original_vol * pct / 100.0)))
        if target >= start_vol:
            return
        ramp = cosine_curve(start_vol, target, max(3, _ATTACK_STEPS // 2))
        step_delay = (self._attack_sec * 0.7) / max(1, len(ramp))
        for step_vol in ramp:
            self._set_volume(step_vol)
            if self._closing:
                return
            self._pause(step_delay)

    def _run_loop(self) -> None:
        while True:
            with self._cond:
                now = self._clock()
                want_duck = self._enabled and now < self._hold_until
                is_ducked = self._ducked
                closing = self._closing

                if closing:
                    break
                if not want_duck and not is_ducked:
                    self._cond.wait(timeout=0.5)
                    continue
                if want_duck and is_ducked:
                    wait_for = max(0.02, self._hold_until - now)
                    self._cond.wait(timeout=min(wait_for, 0.25))
                    continue

            if want_duck and not is_ducked:
                self._duck_down()
            elif not want_duck and is_ducked:
                self._fade_up()

        # Restore smoothly if closing while ducked
        if self._ducked and self._original_volume is not None:
            orig = self._original_volume
            live_vol, muted = self._get_volume_and_mute()
            if live_vol is not None and not muted and not self._user_changed_volume(live_vol):
                self._set_volume(orig)
            with self._cond:
                self._ducked = False
                self._original_volume = None
                self._last_written_volume = None

    def close(self) -> None:
        with self._cond:
            self._closing = True
            self._hold_until = 0.0
            self._cond.notify_all()
        if self._worker.is_alive():
            self._worker.join(timeout=1.0)
