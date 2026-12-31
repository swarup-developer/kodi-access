"""Audio Description (AD) track auto-detection and auto-selection for Kodi."""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

from kodi_rpc import call_jsonrpc

LOGGER = logging.getLogger("kodi_orca.audio_desc")

_AD_PATTERNS = re.compile(
    r"(?:\baudio\s*desc(?:ription|riptive)?\b"
    r"|\bdescriptive(?:\s+audio)?\b"
    r"|\bvisually\s*impaired\b"
    r"|\bfor\s+the\s+blind\b"
    r"|\bnarration\b"
    r"|[\(\[\s_\-]ad[\)\]\s_\-]"
    r"|\bad$)",
    re.IGNORECASE,
)


def is_audio_description_stream(stream: dict[str, Any]) -> bool:
    """Return True if a Kodi audiostream dict represents an Audio Description track."""
    if not isinstance(stream, dict):
        return False
    if stream.get("isvisualimpaired") or stream.get("visualimpaired"):
        return True
    name = str(stream.get("name") or "").strip()
    if name and _AD_PATTERNS.search(name):
        return True
    return False


def find_audio_description_index(
    streams: list[dict[str, Any]],
    current_index: int | None = None,
) -> tuple[int | None, bool]:
    """Return ``(target_index, already_selected)`` for the best AD track found."""
    for pos, stream in enumerate(streams):
        if not isinstance(stream, dict):
            continue
        if is_audio_description_stream(stream):
            idx = stream.get("index", pos)
            if isinstance(idx, int):
                return idx, (current_index == idx)
    return None, False


class AudioDescriptionPreferer:
    """Automatically selects an AD audio track once per newly started video."""

    def __init__(
        self,
        speak: Callable[..., None],
        *,
        enabled: bool = True,
        executor: Callable[[str], str] | None = None,
    ) -> None:
        self._speak = speak
        self.enabled = enabled
        self._executor = executor
        self._last_media_key = ""

    def reset(self) -> None:
        self._last_media_key = ""

    def check_and_select(self) -> bool:
        """Check current playing video once per file; returns True if AD was switched on."""
        if not self.enabled:
            return False

        item_res = call_jsonrpc(
            "Player.GetItem",
            {"playerid": 1, "properties": ["file", "title"]},
            executor=self._executor,
        )
        item = (item_res or {}).get("item") or {}
        if not isinstance(item, dict):
            self._last_media_key = ""
            return False
        media_key = str(item.get("file") or item.get("title") or item.get("label") or "").strip()
        if not media_key:
            self._last_media_key = ""
            return False
        if media_key == self._last_media_key:
            return False

        props = call_jsonrpc(
            "Player.GetProperties",
            {"playerid": 1, "properties": ["audiostreams", "currentaudiostream"]},
            executor=self._executor,
        )
        if not props:
            return False
        streams = props.get("audiostreams")
        if not isinstance(streams, list):
            return False
        if len(streams) < 2:
            # Wait until streams appear; mark checked if only 1 track exists
            if len(streams) == 1:
                self._last_media_key = media_key
            return False

        cur_stream = props.get("currentaudiostream") or {}
        cur_idx = cur_stream.get("index") if isinstance(cur_stream, dict) else None
        ad_idx, already_selected = find_audio_description_index(streams, current_index=cur_idx)
        self._last_media_key = media_key

        if ad_idx is None or already_selected:
            return False

        res = call_jsonrpc(
            "Player.SetAudioStream",
            {"playerid": 1, "stream": ad_idx},
            executor=self._executor,
        )
        if res is not None:
            LOGGER.info("Auto-selected Audio Description track index=%s", ad_idx)
            self._speak("Audio description enabled", interrupt=False, important=True)
            return True
        return False
