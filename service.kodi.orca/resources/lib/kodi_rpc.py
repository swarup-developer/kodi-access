"""Safe wrapper around Kodi's JSON-RPC API (``xbmc.executeJSONRPC``)."""

from __future__ import annotations

import json
import logging
from typing import Any, Callable

LOGGER = logging.getLogger("kodi_orca.rpc")


def call_jsonrpc(
    method: str,
    params: dict[str, Any] | None = None,
    *,
    executor: Callable[[str], str] | None = None,
) -> dict[str, Any] | None:
    """Execute a Kodi JSON-RPC call and return the ``result`` dict, or ``None``."""
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params:
        payload["params"] = params

    raw_req = json.dumps(payload)
    try:
        if executor is not None:
            raw_resp = executor(raw_req)
        else:
            import xbmc  # type: ignore[import-not-found]

            raw_resp = xbmc.executeJSONRPC(raw_req)
        if not raw_resp:
            return None
        data = json.loads(raw_resp)
    except Exception as exc:
        LOGGER.debug("JSON-RPC %s failed: %s", method, exc)
        return None

    if not isinstance(data, dict) or "error" in data:
        LOGGER.debug("JSON-RPC %s error: %s", method, data.get("error") if isinstance(data, dict) else data)
        return None
    result = data.get("result")
    return result if isinstance(result, dict) else {}
