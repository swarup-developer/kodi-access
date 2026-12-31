#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ADDON_ID="service.kodi.orca"
SRC_DIR="${REPO_DIR}/${ADDON_ID}"
KODI_DIR="${HOME}/.kodi"
DEST_DIR="${KODI_DIR}/addons/${ADDON_ID}"
KEYMAPS_DIR="${KODI_DIR}/userdata/keymaps"
DISABLE_OLD=0
USE_LINK=0
WITH_SKIN=0

for arg in "$@"; do
  case "$arg" in
    --disable-old-tts) DISABLE_OLD=1 ;;
    --link) USE_LINK=1 ;;
    --with-skin) WITH_SKIN=1 ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Usage: $0 [--link] [--disable-old-tts] [--with-skin]" >&2
      exit 1
      ;;
  esac
done

mkdir -p "${KODI_DIR}/addons" "${KEYMAPS_DIR}"

rm -rf "${DEST_DIR}"
if [[ "$USE_LINK" -eq 1 ]]; then
  ln -s "${SRC_DIR}" "${DEST_DIR}"
  echo "Linked ${DEST_DIR} -> ${SRC_DIR}"
else
  cp -a "${SRC_DIR}" "${DEST_DIR}"
  find "${DEST_DIR}" -name "__pycache__" -type d -exec rm -rf {} +
  echo "Copied ${SRC_DIR} -> ${DEST_DIR}"
fi

cp -f "${SRC_DIR}/resources/keymap/${ADDON_ID}.keyboard.xml" "${KEYMAPS_DIR}/${ADDON_ID}.keyboard.xml"
echo "Installed keymap to ${KEYMAPS_DIR}/${ADDON_ID}.keyboard.xml"

python3 - <<'PY'
import datetime, os, sqlite3

db_path = os.path.expanduser("~/.kodi/userdata/Database/Addons33.db")
if not os.path.isfile(db_path):
    print("Note: Addons33.db not found; Kodi will register the add-on on next launch.")
    raise SystemExit(0)

conn = sqlite3.connect(db_path)
now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
row = conn.execute("SELECT id FROM installed WHERE addonID = ?", ("service.kodi.orca",)).fetchone()
if row:
    conn.execute(
        "UPDATE installed SET enabled = 1, disabledReason = 0, lastUpdated = ? WHERE addonID = ?",
        (now, "service.kodi.orca"),
    )
else:
    conn.execute(
        "INSERT INTO installed (addonID, enabled, installDate, lastUpdated, lastUsed, origin, disabledReason) VALUES (?, 1, ?, ?, ?, '', 0)",
        ("service.kodi.orca", now, now, now),
    )
conn.commit()
conn.close()
print("Enabled service.kodi.orca in Addons33.db")
PY

if [[ "$DISABLE_OLD" -eq 1 ]]; then
  python3 - <<'PY'
import os, re, sqlite3

db_path = os.path.expanduser("~/.kodi/userdata/Database/Addons33.db")
if os.path.isfile(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute(
        "UPDATE installed SET enabled = 0, disabledReason = 1 WHERE addonID = ?",
        ("service.kodi.tts",),
    )
    conn.commit()
    conn.close()
    print("Disabled legacy service.kodi.tts in Addons33.db (disabledReason=1)")

tts_settings = os.path.expanduser("~/.kodi/userdata/addon_data/service.kodi.tts/settings.xml")
if os.path.isfile(tts_settings):
    with open(tts_settings, "r", encoding="utf-8") as fh:
        content = fh.read()
    updated = re.sub(
        r'(<setting id="reader_on\.tts"[^>]*>)[^<]*(</setting>)',
        r"\1false\2",
        content,
    )
    if updated != content:
        with open(tts_settings, "w", encoding="utf-8") as fh:
            fh.write(updated)
        print("Set reader_on.tts=false in legacy service.kodi.tts settings.xml")
PY
  if [[ -f "${KEYMAPS_DIR}/service.kodi.tts.keyboard.xml" ]]; then
    mv -f "${KEYMAPS_DIR}/service.kodi.tts.keyboard.xml" "${KEYMAPS_DIR}/service.kodi.tts.keyboard.xml.disabled"
    echo "Disabled legacy service.kodi.tts keymap"
  fi
fi

if [[ "$WITH_SKIN" -eq 1 ]]; then
  SKIN_ID="skin.kodiaccess"
  SKIN_SRC="${REPO_DIR}/${SKIN_ID}"
  SKIN_DEST="${KODI_DIR}/addons/${SKIN_ID}"
  rm -rf "${SKIN_DEST}"
  if [[ "$USE_LINK" -eq 1 ]]; then
    ln -s "${SKIN_SRC}" "${SKIN_DEST}"
    echo "Linked ${SKIN_DEST} -> ${SKIN_SRC}"
  else
    cp -a "${SKIN_SRC}" "${SKIN_DEST}"
    echo "Copied ${SKIN_SRC} -> ${SKIN_DEST}"
  fi
fi

echo "Done! Launch Kodi to use Kodi Access."
