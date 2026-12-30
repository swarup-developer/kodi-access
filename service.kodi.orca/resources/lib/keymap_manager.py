"""Install and remove the add-on's keyboard keymap in Kodi userdata."""

from __future__ import annotations

import logging
import os
import shutil

LOGGER = logging.getLogger("kodi_orca.keymap")

KEYMAP_FILENAME = "service.kodi.orca.keyboard.xml"


def install_keymap(addon_path: str, userdata_keymaps_dir: str) -> bool:
    """Copy the bundled keymap into userdata/keymaps if missing or changed.

    Returns True if the file was written (caller should reload keymaps).
    """
    src = os.path.join(addon_path, "resources", "keymap", KEYMAP_FILENAME)
    dst = os.path.join(userdata_keymaps_dir, KEYMAP_FILENAME)
    if not os.path.isfile(src):
        LOGGER.warning("Bundled keymap not found: %s", src)
        return False

    os.makedirs(userdata_keymaps_dir, exist_ok=True)
    with open(src, "rb") as fh:
        src_bytes = fh.read()
    if os.path.isfile(dst):
        try:
            with open(dst, "rb") as fh:
                if fh.read() == src_bytes:
                    return False
        except OSError:
            pass

    shutil.copyfile(src, dst)
    LOGGER.info("Installed keymap to %s", dst)
    return True


def remove_keymap(userdata_keymaps_dir: str) -> bool:
    """Remove the installed keymap if present. Returns True if removed."""
    dst = os.path.join(userdata_keymaps_dir, KEYMAP_FILENAME)
    if os.path.isfile(dst):
        try:
            os.remove(dst)
            LOGGER.info("Removed keymap %s", dst)
            return True
        except OSError as exc:
            LOGGER.warning("Could not remove keymap %s: %s", dst, exc)
    return False
