#!/usr/bin/env python3
"""Package service.kodi.orca (and optionally skin.kodiaccess) into Kodi-installable ZIPs."""

from __future__ import annotations

import argparse
import pathlib
import re
import xml.etree.ElementTree as ET
import zipfile

_UNSAFE_XML_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_MAX_XML_BYTES = 256 * 1024

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADDON_DIR = ROOT / "service.kodi.orca"
SKIN_DIR = ROOT / "skin.kodiaccess"
DIST_DIR = ROOT / "dist"


def _package_dir(src_dir: pathlib.Path, out_name_prefix: str | None = None) -> pathlib.Path:
    addon_xml = src_dir / "addon.xml"
    raw = addon_xml.read_bytes()
    if len(raw) > _MAX_XML_BYTES:
        raise ValueError(f"addon.xml exceeds maximum size ({len(raw)} bytes)")
    if _UNSAFE_XML_RE.search(raw):
        raise ValueError("Unsafe DTD/ENTITY declaration in addon.xml")
    # DTD/ENTITY rejected and capped at 256 KB above (stdlib-only for Kodi compatibility)
    attrib = ET.fromstring(raw).attrib  # nosec B314
    addon_id = attrib["id"]
    version = attrib["version"]

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    prefix = out_name_prefix or addon_id
    out_zip = DIST_DIR / f"{prefix}-{version}.zip"
    if out_zip.exists():
        out_zip.unlink()

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(src_dir.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
                continue
            arcname = pathlib.Path(addon_id) / path.relative_to(src_dir)
            zf.write(path, arcname.as_posix())

    print(f"Built {out_zip}")
    return out_zip


def build_zip() -> pathlib.Path:
    return _package_dir(ADDON_DIR, out_name_prefix="kodi-access")


def build_skin_zip() -> pathlib.Path:
    return _package_dir(SKIN_DIR, out_name_prefix="skin.kodiaccess")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Kodi Access ZIP packages.")
    parser.add_argument("--skin", action="store_true", help="Build only skin.kodiaccess ZIP.")
    parser.add_argument("--all", action="store_true", help="Build both add-on and skin ZIPs.")
    args = parser.parse_args()
    if args.skin:
        build_skin_zip()
    elif args.all:
        build_zip()
        build_skin_zip()
    else:
        build_zip()


if __name__ == "__main__":
    main()
