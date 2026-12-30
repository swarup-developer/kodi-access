"""Install and remove the add-on's keyboard keymap in Kodi userdata safely."""

from __future__ import annotations

import logging
import os
import tempfile

LOGGER = logging.getLogger("kodi_orca.keymap")

KEYMAP_FILENAME = "service.kodi.orca.keyboard.xml"


def install_keymap(addon_path: str, userdata_keymaps_dir: str) -> bool:
    """Atomically copy the bundled keymap into userdata/keymaps if missing or changed.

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
    if os.path.isfile(dst) and not os.path.islink(dst):
        try:
            with open(dst, "rb") as fh:
                if fh.read() == src_bytes:
                    return False
        except OSError:
            pass

    fd, tmp_path = tempfile.mkstemp(prefix=".keymap_", dir=userdata_keymaps_dir)
    try:
        try:
            os.fchmod(fd, 0o644)
        except Exception:
            pass
        with os.fdopen(fd, "wb") as fh:
            fh.write(src_bytes)
        os.replace(tmp_path, dst)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    LOGGER.info("Installed keymap to %s", dst)
    return True


def remove_keymap(userdata_keymaps_dir: str) -> bool:
    """Remove the installed keymap if present. Returns True if removed."""
    dst = os.path.join(userdata_keymaps_dir, KEYMAP_FILENAME)
    if os.path.lexists(dst):
        try:
            os.remove(dst)
            LOGGER.info("Removed keymap %s", dst)
            return True
        except OSError as exc:
            LOGGER.warning("Could not remove keymap %s: %s", dst, exc)
    return False
