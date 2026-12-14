#!/bin/bash
set -euo pipefail

APP="$HOME/Library/Application Support/LaifuDreams"
DB="$APP/data/laifudreams.db"
PRODUCTS="$APP/static/products"
LOCAL_ROOT="$HOME/Library/Application Support/LaifuDreams-Backups"
USB_ROOT="/Volumes/BACKUP/LaifuDreams-Backups"
REQUIRE_USB=0

if [ "${1:-}" = "--require-usb" ]; then
  REQUIRE_USB=1
elif [ -n "${1:-}" ]; then
  echo "Usage: $0 [--require-usb]" >&2
  exit 2
fi

die() { echo "ERROR: $*" >&2; exit 1; }

[ -f "$DB" ] || die "Missing database: $DB"
[ -d "$PRODUCTS" ] || die "Missing products directory: $PRODUCTS"

STAMP="$(date +%Y%m%d_%H%M%S)"
mkdir -p "$LOCAL_ROOT"
TMP="$LOCAL_ROOT/.backup-$STAMP.tmp.$$"
FINAL="$LOCAL_ROOT/backup-$STAMP"

cleanup() {
  rm -rf "$TMP" 2>/dev/null || true
}
trap cleanup EXIT

mkdir -p "$TMP/products"

"$APP/.venv/bin/python" - "$DB" "$TMP/laifudreams.db" <<'PY'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
s = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
d = sqlite3.connect(dst)
try:
    s.backup(d)
finally:
    d.close()
    s.close()
PY

CHECK="$("$APP/.venv/bin/python" - "$TMP/laifudreams.db" <<'PY'
import sqlite3, sys
path = sys.argv[1]
try:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        print(con.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        con.close()
except Exception as exc:
    print(f"ERROR: {exc}")
PY
)"
[ "$CHECK" = "ok" ] || die "Backup database integrity_check failed: $CHECK"

cp -R "$PRODUCTS/." "$TMP/products/"

"$APP/.venv/bin/python" - "$TMP" <<'PY'
from pathlib import Path
import hashlib, sqlite3, sys, json, os

root = Path(sys.argv[1])
db = root / "laifudreams.db"
products = root / "products"

def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
try:
    integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
    product_rows = con.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    category_rows = con.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
    schema_migrations = [list(r) for r in con.execute(
        "SELECT version,name FROM schema_migrations ORDER BY version"
    ).fetchall()]
finally:
    con.close()

files = sorted(p for p in products.rglob("*") if p.is_file())
manifest = {
    "format": 2,
    "database": "laifudreams.db",
    "database_sha256": sha256(db),
    "database_integrity": integrity,
    "product_rows": product_rows,
    "category_rows": category_rows,
    "schema_migrations": schema_migrations,
    "preview_file_count": len(files),
    "preview_files": [
        {
            "path": str(p.relative_to(products)),
            "sha256": sha256(p),
            "size": p.stat().st_size,
        }
        for p in files
    ],
}
(root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
PY

mv "$TMP" "$FINAL"
trap - EXIT

USB_STATUS="skipped"
if mount | grep -Fq "on /Volumes/BACKUP "; then
  mkdir -p "$USB_ROOT"
  USB_TMP="$USB_ROOT/.backup-$STAMP.tmp.$$"
  USB_FINAL="$USB_ROOT/backup-$STAMP"
  rm -rf "$USB_TMP"
  if cp -R "$FINAL" "$USB_TMP"; then
  mv "$USB_TMP" "$USB_FINAL"

  USB_CHECK="$("$APP/.venv/bin/python" - "$USB_FINAL/laifudreams.db" <<'PY'
import sqlite3, sys
path = sys.argv[1]
try:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        print(con.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        con.close()
except Exception as exc:
    print(f"ERROR: {exc}")
PY
)"
  [ "$USB_CHECK" = "ok" ] || die "USB backup database integrity_check failed: $USB_CHECK"

  "$APP/.venv/bin/python" - "$FINAL" "$USB_FINAL" <<'PY'
from pathlib import Path
import hashlib, json, sys

a = Path(sys.argv[1])
b = Path(sys.argv[2])

def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

ma = json.loads((a / "manifest.json").read_text())
mb = json.loads((b / "manifest.json").read_text())
if ma != mb:
    raise SystemExit("USB manifest does not match local manifest")
if sha256(a / "laifudreams.db") != sha256(b / "laifudreams.db"):
    raise SystemExit("USB DB checksum mismatch")
print("USB copy verification: PASSED")
PY
    USB_STATUS="verified"
  elif [ "$REQUIRE_USB" = "1" ]; then
    die "Required USB copy failed. Local backup saved at $FINAL"
  else
    USB_STATUS="copy-failed"
    echo "WARNING: USB copy failed. Local backup saved at $FINAL" >&2
  fi
elif [ "$REQUIRE_USB" = "1" ]; then
  die "USB /Volumes/BACKUP is required for this run but is not mounted."
fi

"$APP/.venv/bin/python" - "$LOCAL_ROOT" 7 <<'PY'
from pathlib import Path
import shutil, sys, re

root = Path(sys.argv[1])
keep = int(sys.argv[2])
pat = re.compile(r"^backup-\d{8}_\d{6}$")
items = sorted((p for p in root.iterdir() if p.is_dir() and pat.match(p.name)), key=lambda p: p.name)
for p in items[:-keep]:
    shutil.rmtree(p)
PY

if [ -d "$USB_ROOT" ]; then
  "$APP/.venv/bin/python" - "$USB_ROOT" 30 <<'PY'
from pathlib import Path
import shutil, sys, re

root = Path(sys.argv[1])
keep = int(sys.argv[2])
pat = re.compile(r"^backup-\d{8}_\d{6}$")
items = sorted((p for p in root.iterdir() if p.is_dir() and pat.match(p.name)), key=lambda p: p.name)
for p in items[:-keep]:
    shutil.rmtree(p)
PY
fi

echo "LAIFUDREAMS BACKUP SUCCESS"
echo "Local: $FINAL"
echo "USB: $USB_STATUS"
