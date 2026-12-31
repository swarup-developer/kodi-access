"""Smart Subtitle Reader with automatic volume ducking for external SRT/VTT files.

Polls Kodi's active player position via JSON-RPC, locates matching external
``.srt`` or ``.vtt`` subtitle files alongside the playing media (or from the
active subtitle path), speaks each cue cleanly on time, and optionally ducks
media volume while reading.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Callable

from kodi_rpc import call_jsonrpc
from text_utils import clean_kodi_text

LOGGER = logging.getLogger("kodi_orca.subtitles")

_TIMESTAMP_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
)
_VTT_SHORT_RE = re.compile(r"(\d{2}):(\d{2})\.(\d{3})\s*-->\s*(\d{2}):(\d{2})\.(\d{3})")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_ASS_TAG_RE = re.compile(r"\{\\[^}]*\}")
_MAX_SUB_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class SubtitleCue:
    start_sec: float
    end_sec: float
    text: str


def _to_sec(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600.0 + int(m) * 60.0 + int(s) + int(ms) / 1000.0


def parse_subtitle_text(raw: str) -> list[SubtitleCue]:
    """Parse SRT or WebVTT text into sorted ``SubtitleCue`` entries."""
    cues: list[SubtitleCue] = []
    blocks = re.split(r"\r?\n\s*\r?\n", raw.strip())
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        if lines[0].upper().startswith("WEBVTT") or lines[0].upper().startswith("NOTE"):
            continue
        ts_idx = -1
        start_sec = end_sec = 0.0
        for idx, line in enumerate(lines[:3]):
            m = _TIMESTAMP_RE.search(line)
            if m:
                start_sec = _to_sec(m.group(1), m.group(2), m.group(3), m.group(4))
                end_sec = _to_sec(m.group(5), m.group(6), m.group(7), m.group(8))
                ts_idx = idx
                break
            m2 = _VTT_SHORT_RE.search(line)
            if m2:
                start_sec = _to_sec("0", m2.group(1), m2.group(2), m2.group(3))
                end_sec = _to_sec("0", m2.group(4), m2.group(5), m2.group(6))
                ts_idx = idx
                break
        if ts_idx < 0:
            continue
        body = " ".join(lines[ts_idx + 1 :])
        body = _ASS_TAG_RE.sub("", body)
        body = _HTML_TAG_RE.sub("", body)
        cleaned = clean_kodi_text(body)
        if cleaned and end_sec >= start_sec:
            cues.append(SubtitleCue(start_sec=start_sec, end_sec=end_sec, text=cleaned))
    cues.sort(key=lambda c: c.start_sec)
    return cues


def find_external_subtitle(media_path: str) -> str | None:
    """Look for a matching local .srt or .vtt file next to ``media_path``."""
    if not media_path or "://" in media_path:
        return None
    if not os.path.isfile(media_path):
        return None
    directory = os.path.dirname(media_path)
    stem = os.path.splitext(os.path.basename(media_path))[0].lower()
    exact_candidates = [
        os.path.join(directory, os.path.splitext(os.path.basename(media_path))[0] + ext)
        for ext in (".srt", ".vtt")
    ]
    for cand in exact_candidates:
        if os.path.isfile(cand) and not os.path.islink(cand):
            return cand
    try:
        for entry in sorted(os.listdir(directory)):
            low = entry.lower()
            if low.startswith(stem + ".") and (low.endswith(".srt") or low.endswith(".vtt")):
                full = os.path.join(directory, entry)
                if os.path.isfile(full) and not os.path.islink(full):
                    return full
    except OSError:
        return None
    return None


def _player_time_to_sec(time_obj: object) -> float | None:
    if not isinstance(time_obj, dict):
        return None
    try:
        h = int(time_obj.get("hours", 0) or 0)
        m = int(time_obj.get("minutes", 0) or 0)
        s = int(time_obj.get("seconds", 0) or 0)
        ms = int(time_obj.get("milliseconds", 0) or 0)
    except (TypeError, ValueError):
        return None
    return h * 3600.0 + m * 60.0 + s + ms / 1000.0


class SmartSubtitleReader:
    """Reads external subtitles synchronized to playback with optional volume ducking."""

    def __init__(
        self,
        speak: Callable[..., None],
        *,
        enabled: bool = False,
        duck_volume: bool = True,
        duck_percent: int = 45,
        use_external_ducker: bool = False,
        executor: Callable[[str], str] | None = None,
    ) -> None:
        self._speak = speak
        self.enabled = enabled
        self.duck_volume = duck_volume
        self.duck_percent = max(15, min(90, int(duck_percent)))
        self._use_external_ducker = use_external_ducker
        self._executor = executor

        self._media_file = ""
        self._subtitle_file = ""
        self._cues: list[SubtitleCue] = []
        self._last_cue_idx = -1
        self._saved_volume: int | None = None
        self._ducked = False
        self._status = "off"

    @property
    def status(self) -> str:
        if not self.enabled:
            return "off"
        return self._status

    def _restore_volume(self) -> None:
        if self._ducked and self._saved_volume is not None:
            call_jsonrpc(
                "Application.SetVolume",
                {"volume": self._saved_volume},
                executor=self._executor,
            )
        self._ducked = False
        self._saved_volume = None

    def _apply_duck(self) -> None:
        if self._use_external_ducker or not self.duck_volume or self._ducked:
            return
        res = call_jsonrpc(
            "Application.GetProperties",
            {"properties": ["volume", "muted"]},
            executor=self._executor,
        )
        if not res or res.get("muted"):
            return
        vol = res.get("volume")
        if isinstance(vol, int) and vol > 20:
            self._saved_volume = vol
            target = max(15, int(vol * self.duck_percent / 100.0))
            if target < vol:
                call_jsonrpc(
                    "Application.SetVolume",
                    {"volume": target},
                    executor=self._executor,
                )
                self._ducked = True

    def reset(self) -> None:
        self._restore_volume()
        self._media_file = ""
        self._subtitle_file = ""
        self._cues = []
        self._last_cue_idx = -1
        self._status = "idle" if self.enabled else "off"

    def set_enabled(self, enabled: bool) -> None:
        if self.enabled == enabled:
            return
        self.enabled = enabled
        if not enabled:
            self.reset()
        else:
            self._status = "active"

    def _load_for_file(self, media_file: str) -> None:
        self._media_file = media_file
        self._cues = []
        self._last_cue_idx = -1
        sub_path = find_external_subtitle(media_file)
        if not sub_path:
            self._subtitle_file = ""
            self._status = "no external subtitle file"
            return
        try:
            if os.path.getsize(sub_path) > _MAX_SUB_BYTES:
                self._status = "subtitle file too large"
                return
            with open(sub_path, "r", encoding="utf-8", errors="replace") as fh:
                self._cues = parse_subtitle_text(fh.read())
            self._subtitle_file = sub_path
            self._status = f"reading {os.path.basename(sub_path)}" if self._cues else "empty subtitle"
        except OSError:
            self._subtitle_file = ""
            self._status = "could not read subtitle"

    def tick(self) -> None:
        """Advance subtitle reader against Kodi's current playback position."""
        if not self.enabled:
            if self._ducked:
                self._restore_volume()
            return

        # Query active video player (playerid 1) directly
        props = call_jsonrpc(
            "Player.GetProperties",
            {"playerid": 1, "properties": ["time", "speed", "subtitleenabled"]},
            executor=self._executor,
        )
        if not props or props.get("speed", 0) == 0:
            if self._ducked:
                self._restore_volume()
            return

        cur_sec = _player_time_to_sec(props.get("time"))
        if cur_sec is None:
            return

        item_res = call_jsonrpc(
            "Player.GetItem",
            {"playerid": 1, "properties": ["file"]},
            executor=self._executor,
        )
        item = (item_res or {}).get("item") or {}
        media_file = str(item.get("file") or "").strip() if isinstance(item, dict) else ""
        if media_file and media_file != self._media_file:
            self._load_for_file(media_file)

        if not self._cues:
            return

        # Find cue covering cur_sec
        active_idx = -1
        for idx, cue in enumerate(self._cues):
            if cue.start_sec <= cur_sec <= cue.end_sec:
                active_idx = idx
                break
            if cue.start_sec > cur_sec:
                break

        if active_idx >= 0:
            if active_idx != self._last_cue_idx:
                self._last_cue_idx = active_idx
                self._apply_duck()
                self._speak(self._cues[active_idx].text, interrupt=True, remember=False)
        else:
            if self._ducked:
                self._restore_volume()
            self._last_cue_idx = -1

    def close(self) -> None:
        self._restore_volume()
