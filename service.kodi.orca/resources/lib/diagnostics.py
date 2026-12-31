"""In-app diagnostics report generator for troubleshooting Kodi Access."""

from __future__ import annotations

import collections
import os
import platform
import re
import sys
import tempfile
import time
from typing import Any

_AUTH_BEARER_RE = re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)(\S+)")
_URL_CRED_RE = re.compile(r"(?i)(https?://)([^/\s:@]+):([^/\s@]+)@")
_REDACT_RE = re.compile(
    r"(?i)(token|password|passwd|pwd|pass|api[_-]?key|secret|auth|sig|authorization)"
    r"(\s*[:=]\s*)(?!Bearer\s+\[REDACTED\])([^\s&;,\"']+)"
)


def _redact(line: str) -> str:
    line = _AUTH_BEARER_RE.sub(r"\1[REDACTED]", line)
    line = _URL_CRED_RE.sub(r"\1\2:[REDACTED]@", line)
    return _REDACT_RE.sub(r"\1\2[REDACTED]", line)


def build_diagnostics_text(
    *,
    version: str,
    backend: str,
    settings_summary: dict[str, Any],
    kodi_log_path: str | None = None,
    max_log_lines: int = 60,
) -> str:
    lines = [
        "Kodi Access Diagnostics Report",
        f"Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"Add-on version: {version}",
        f"Active backend: {backend}",
        f"Python: {sys.version.split()[0]}",
        f"Platform: {platform.platform()}",
        f"Session type: {os.environ.get('XDG_SESSION_TYPE', 'unknown')}",
        "",
        "Settings:",
    ]
    for key, val in sorted(settings_summary.items()):
        lines.append(f"  {key}: {val}")

    if kodi_log_path and os.path.isfile(kodi_log_path) and not os.path.islink(kodi_log_path):
        lines.append("")
        lines.append(f"Recent relevant Kodi log lines (max {max_log_lines}):")
        try:
            tail: collections.deque[str] = collections.deque(maxlen=max(1, int(max_log_lines)))
            tokens = ("service.kodi.orca", "kodi_orca", "window translator", "pvr.iptvsimple")
            with open(kodi_log_path, "r", encoding="utf-8", errors="replace") as fh:
                for ln in fh:
                    low = ln.lower()
                    if any(tok in low for tok in tokens):
                        tail.append(_redact(ln.rstrip()))
            lines.extend(tail)
        except OSError as exc:
            lines.append(f"  Could not read log: {exc}")

    return "\n".join(lines) + "\n"


def save_diagnostics_report(dest_path: str, content: str) -> str:
    if os.path.islink(dest_path):
        raise ValueError(f"Refusing to write diagnostics report to symlink: {dest_path!r}")
    directory = os.path.dirname(os.path.abspath(dest_path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".diag_", dir=directory)
    try:
        try:
            os.fchmod(fd, 0o600)
        except Exception:
            pass
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_path, dest_path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return dest_path
