"""EPG Reminder Alerts: schedule upcoming Live TV reminders with one-key switch."""

from __future__ import annotations

import calendar
import json
import logging
import os
import tempfile
import time
from dataclasses import dataclass
from typing import Any, Callable

from kodi_rpc import call_jsonrpc

LOGGER = logging.getLogger("kodi_orca.reminders")

_MAX_REMINDERS_BYTES = 512 * 1024
DEFAULT_LEAD_SEC = 300.0  # 5 minutes before program starts


@dataclass(frozen=True)
class EpgReminder:
    channel_id: int
    channel_name: str
    title: str
    start_ts: float
    lead_sec: float = DEFAULT_LEAD_SEC
    triggered: bool = False

    @property
    def key(self) -> str:
        return f"{self.channel_id}:{int(self.start_ts)}:{self.title.lower()}"

    def display_label(self, now: float | None = None) -> str:
        cur = time.time() if now is None else now
        mins = max(0, int((self.start_ts - cur + 59) // 60))
        when = time.strftime("%H:%M", time.localtime(self.start_ts))
        return f"{self.title} on {self.channel_name} at {when} (in {mins} min)"


def parse_kodi_timestamp(raw: str | None) -> float | None:
    """Parse Kodi UTC EPG timestamps like '2026-12-31 14:30:00' into epoch seconds."""
    if not raw:
        return None
    cleaned = raw.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            st = time.strptime(cleaned, fmt)
            return float(calendar.timegm(st))
        except ValueError:
            continue
    return None


def _atomic_write_json(path: str, payload: object) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".rem_", dir=directory)
    try:
        try:
            os.fchmod(fd, 0o600)
        except Exception:
            pass
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def load_reminders(path: str | None) -> list[EpgReminder]:
    if not path or not os.path.isfile(path):
        return []
    try:
        if os.path.getsize(path) > _MAX_REMINDERS_BYTES:
            return []
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, list):
            return []
        reminders: list[EpgReminder] = []
        for raw in data:
            if not isinstance(raw, dict):
                continue
            cid = raw.get("channel_id")
            if not isinstance(cid, int):
                continue
            title = str(raw.get("title") or "").strip()
            cname = str(raw.get("channel_name") or "").strip()
            if not title or not cname:
                continue
            reminders.append(
                EpgReminder(
                    channel_id=cid,
                    channel_name=cname,
                    title=title,
                    start_ts=float(raw.get("start_ts") or 0.0),
                    lead_sec=float(raw.get("lead_sec") or DEFAULT_LEAD_SEC),
                    triggered=bool(raw.get("triggered", False)),
                )
            )
        reminders.sort(key=lambda r: r.start_ts)
        return reminders
    except Exception:
        return []


def save_reminders(path: str | None, reminders: list[EpgReminder]) -> None:
    if not path:
        return
    payload = [
        {
            "channel_id": r.channel_id,
            "channel_name": r.channel_name,
            "title": r.title,
            "start_ts": r.start_ts,
            "lead_sec": r.lead_sec,
            "triggered": r.triggered,
        }
        for r in reminders
    ]
    try:
        _atomic_write_json(path, payload)
    except Exception as exc:
        LOGGER.debug("Could not save reminders: %s", exc)


def add_reminder(path: str | None, reminder: EpgReminder) -> bool:
    """Add a reminder if not already present. Returns True if newly added."""
    reminders = load_reminders(path)
    if any(r.key == reminder.key for r in reminders):
        return False
    reminders.append(reminder)
    reminders.sort(key=lambda r: r.start_ts)
    save_reminders(path, reminders)
    return True


def remove_reminder(path: str | None, reminder_key: str) -> bool:
    reminders = load_reminders(path)
    kept = [r for r in reminders if r.key != reminder_key]
    if len(kept) == len(reminders):
        return False
    save_reminders(path, kept)
    return True


def pop_due_reminders(
    path: str | None,
    *,
    now: float | None = None,
) -> list[EpgReminder]:
    """Return reminders entering their lead window and prune expired ones."""
    cur = time.time() if now is None else now
    reminders = load_reminders(path)
    if not reminders:
        return []

    due: list[EpgReminder] = []
    updated: list[EpgReminder] = []
    changed = False

    for rem in reminders:
        # Drop reminders more than 10 minutes past start
        if cur > rem.start_ts + 600.0:
            changed = True
            continue
        if not rem.triggered and cur >= (rem.start_ts - rem.lead_sec):
            due.append(rem)
            updated.append(
                EpgReminder(
                    channel_id=rem.channel_id,
                    channel_name=rem.channel_name,
                    title=rem.title,
                    start_ts=rem.start_ts,
                    lead_sec=rem.lead_sec,
                    triggered=True,
                )
            )
            changed = True
        else:
            updated.append(rem)

    if changed:
        save_reminders(path, updated)
    return due


def fetch_upcoming_broadcasts(
    channel_id: int,
    *,
    limit: int = 12,
    executor: Callable[[str], str] | None = None,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Fetch upcoming EPG broadcasts for ``channel_id`` via Kodi JSON-RPC."""
    res = call_jsonrpc(
        "PVR.GetBroadcasts",
        {
            "channelid": channel_id,
            "properties": ["title", "starttime", "endtime", "plot"],
            "limits": {"start": 0, "end": limit},
        },
        executor=executor,
    )
    cur = time.time() if now is None else now
    upcoming: list[dict[str, Any]] = []
    for raw in (res or {}).get("broadcasts") or []:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        start_ts = parse_kodi_timestamp(str(raw.get("starttime") or ""))
        if not title or start_ts is None:
            continue
        if start_ts > cur + 30.0:
            upcoming.append(
                {
                    "title": title,
                    "start_ts": start_ts,
                    "starttime": str(raw.get("starttime") or ""),
                    "plot": str(raw.get("plot") or ""),
                }
            )
    return upcoming
