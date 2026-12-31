#!/usr/bin/env python3
"""Extract a short 'What's New' note for the current addon.xml version."""

from __future__ import annotations

import pathlib
import re
import sys
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADDON_XML = ROOT / "service.kodi.orca" / "addon.xml"
CHANGELOG = ROOT / "CHANGELOG.md"
_UNSAFE_XML_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


_MAX_XML_BYTES = 256 * 1024


def get_addon_version(addon_xml: pathlib.Path = ADDON_XML) -> str:
    raw = addon_xml.read_bytes()
    if len(raw) > _MAX_XML_BYTES:
        raise ValueError(f"addon.xml exceeds maximum size ({len(raw)} bytes)")
    if _UNSAFE_XML_RE.search(raw):
        raise ValueError("Unsafe DTD/ENTITY declaration in addon.xml")
    # DTD/ENTITY rejected and capped at 256 KB above (stdlib-only for Kodi compatibility)
    root = ET.fromstring(raw)  # nosec B314
    version = root.attrib.get("version", "").strip()
    if not version:
        raise ValueError("Missing version in addon.xml")
    return version


def extract_whats_new(
    version: str,
    changelog_path: pathlib.Path = CHANGELOG,
    *,
    max_items: int = 4,
) -> str:
    if not changelog_path.is_file():
        return f"What's New\n- Release v{version} with bug fixes and improvements."

    text = changelog_path.read_text(encoding="utf-8")
    target = re.escape(version.lstrip("vV"))
    pattern = re.compile(
        rf"^##\s+v?{target}\b[^\n]*\n(.*?)(?=^##\s+|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    match = pattern.search(text)
    if not match:
        return f"What's New\n- Release v{version} with bug fixes and improvements."

    bullets = [
        line.strip()
        for line in match.group(1).splitlines()
        if line.strip().startswith("-")
    ][:max_items]

    if not bullets:
        return f"What's New\n- Release v{version} with bug fixes and improvements."
    return "What's New\n" + "\n".join(bullets)


def main() -> int:
    version = sys.argv[1].lstrip("vV") if len(sys.argv) > 1 else get_addon_version()
    print(extract_whats_new(version))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
