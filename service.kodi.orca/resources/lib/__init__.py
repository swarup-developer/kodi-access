"""Kodi Orca Screen Reader add-on package (version read dynamically from addon.xml)."""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET

_UNSAFE_XML_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_ADDON_XML_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, "addon.xml")
)


def get_version(addon_xml_path: str = _ADDON_XML_PATH) -> str:
    """Read the add-on version dynamically from ``addon.xml`` (single source of truth)."""
    with open(addon_xml_path, "rb") as fh:
        raw = fh.read(256 * 1024)
    if _UNSAFE_XML_RE.search(raw):
        raise ValueError("Unsafe DTD/ENTITY declaration in addon.xml")
    # DTD/ENTITY rejected and capped at 256 KB above (stdlib-only for Kodi compatibility)
    root = ET.fromstring(raw)  # nosec B314
    version = root.attrib.get("version", "").strip()
    if not version:
        raise ValueError("Missing version attribute in addon.xml")
    return version


try:
    __version__ = get_version()
except Exception:
    __version__ = "unknown"
