#!/usr/bin/env python3
"""Package service.kodi.orca into a clean Kodi-installable ZIP archive."""

from __future__ import annotations

import pathlib
import xml.etree.ElementTree as ET
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADDON_DIR = ROOT / "service.kodi.orca"
DIST_DIR = ROOT / "dist"


def build_zip() -> pathlib.Path:
    addon_xml = ADDON_DIR / "addon.xml"
    tree = ET.parse(addon_xml)
    attrib = tree.getroot().attrib
    addon_id = attrib["id"]
    version = attrib["version"]

    DIST_DIR.mkdir(parents=True, exist_ok=True)
    out_zip = DIST_DIR / f"kodi-access-{version}.zip"
    if out_zip.exists():
        out_zip.unlink()

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(ADDON_DIR.rglob("*")):
            if not path.is_file():
                continue
            if "__pycache__" in path.parts or path.suffix in {".pyc", ".pyo"}:
                continue
            arcname = pathlib.Path(addon_id) / path.relative_to(ADDON_DIR)
            zf.write(path, arcname.as_posix())

    print(f"Built {out_zip}")
    return out_zip


if __name__ == "__main__":
    build_zip()
