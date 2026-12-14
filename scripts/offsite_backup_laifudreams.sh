#!/bin/bash
set -euo pipefail

APP="$HOME/Library/Application Support/LaifuDreams"
BACKUP_SCRIPT="$APP/scripts/backup_laifudreams.sh"
SOURCE_EXPORT="$APP/scripts/export_source.sh"
LOCAL_ROOT="$HOME/Library/Application Support/LaifuDreams-Backups"
ROOT_FILE="$LOCAL_ROOT/offsite-root.txt"
PY="$APP/.venv/bin/python"
REQUIRE_USB=0

if [ "${1:-}" = "--require-usb" ]; then
  REQUIRE_USB=1
elif [ -n "${1:-}" ]; then
  echo "Usage: $0 [--require-usb]" >&2
  exit 2
fi

die() { echo "ERROR: $*" >&2; exit 1; }
[ -x "$PY" ] || die "Virtualenv Python missing: $PY"
[ -x "$BACKUP_SCRIPT" ] || die "Backup script missing: $BACKUP_SCRIPT"
[ -x "$SOURCE_EXPORT" ] || die "Safe source exporter missing: $SOURCE_EXPORT"
[ -f "$ROOT_FILE" ] || die "Off-site destination is not configured: $ROOT_FILE"

OFFSITE_ROOT="$("$PY" - "$ROOT_FILE" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
raw = p.read_text(encoding='utf-8').strip()
if not raw:
    raise SystemExit('offsite-root.txt is empty')
print(str(Path(raw).expanduser()))
PY
)"
[ -n "$OFFSITE_ROOT" ] || die "Off-site destination is empty"
mkdir -p "$OFFSITE_ROOT"
[ -d "$OFFSITE_ROOT" ] || die "Unable to create off-site destination: $OFFSITE_ROOT"
[ -w "$OFFSITE_ROOT" ] || die "Off-site destination is not writable: $OFFSITE_ROOT"

# Always create a fresh, SQLite-consistent local generation first. USB is copied
# when mounted; installation/verification can require USB explicitly.
if [ "$REQUIRE_USB" = "1" ]; then
  "$BACKUP_SCRIPT" --require-usb
else
  "$BACKUP_SCRIPT"
fi

LATEST="$(find "$LOCAL_ROOT" -maxdepth 1 -type d -name 'backup-[0-9]*_[0-9]*' -print | sort | tail -1)"
[ -n "$LATEST" ] || die "No local backup generation found after backup run"
[ -f "$LATEST/manifest.json" ] || die "Latest local backup has no manifest: $LATEST"
NAME="$(basename "$LATEST")"
TMP="$OFFSITE_ROOT/.${NAME}.tmp.$$"
FINAL="$OFFSITE_ROOT/$NAME"
rm -rf "$TMP"
trap 'rm -rf "$TMP" 2>/dev/null || true' EXIT

# Validate the source generation fully before copying it off-device/cloudward.
"$PY" - "$LATEST" <<'PY'
from pathlib import Path
import hashlib, json, sqlite3, sys
root = Path(sys.argv[1])
manifest = json.loads((root / 'manifest.json').read_text(encoding='utf-8'))
if manifest.get('format') != 2:
    raise SystemExit('source backup manifest is not format 2')

def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

db = root / manifest.get('database', 'laifudreams.db')
if not db.is_file():
    raise SystemExit('source backup DB missing')
if sha256(db) != manifest.get('database_sha256'):
    raise SystemExit('source backup DB checksum mismatch')
con = sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=5)
try:
    if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
        raise SystemExit('source backup DB integrity_check failed')
finally:
    con.close()
products = root / 'products'
expected = {x['path']: x for x in manifest.get('preview_files', [])}
files = sorted(p for p in products.rglob('*') if p.is_file())
if len(files) != manifest.get('preview_file_count'):
    raise SystemExit('source preview file count mismatch')
for p in files:
    rel = str(p.relative_to(products))
    item = expected.get(rel)
    if item is None or sha256(p) != item.get('sha256'):
        raise SystemExit(f'source preview checksum mismatch: {rel}')
print('Source generation verification: PASSED')
PY

# Atomic-ish generation copy: readers never see a partially named backup folder.
ditto "$LATEST" "$TMP"
rm -rf "$FINAL"
mv "$TMP" "$FINAL"
trap - EXIT

# Verify the off-site copy independently against its own manifest and source.
"$PY" - "$LATEST" "$FINAL" <<'PY'
from pathlib import Path
import hashlib, json, sqlite3, sys
src, dst = Path(sys.argv[1]), Path(sys.argv[2])

def sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

sm = json.loads((src / 'manifest.json').read_text(encoding='utf-8'))
dm = json.loads((dst / 'manifest.json').read_text(encoding='utf-8'))
if sm != dm:
    raise SystemExit('off-site manifest does not match local source manifest')
db = dst / dm.get('database', 'laifudreams.db')
if sha256(db) != dm.get('database_sha256'):
    raise SystemExit('off-site DB checksum mismatch')
con = sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=5)
try:
    if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
        raise SystemExit('off-site DB integrity_check failed')
finally:
    con.close()
products = dst / 'products'
expected = {x['path']: x for x in dm.get('preview_files', [])}
files = sorted(p for p in products.rglob('*') if p.is_file())
if len(files) != dm.get('preview_file_count'):
    raise SystemExit('off-site preview file count mismatch')
for p in files:
    rel = str(p.relative_to(products))
    item = expected.get(rel)
    if item is None or sha256(p) != item.get('sha256'):
        raise SystemExit(f'off-site preview checksum mismatch: {rel}')
print('Off-site copy verification: PASSED')
PY

# Create a fail-closed source-only export as the second half of disaster recovery.
# The project's exporter excludes credentials, live DB rows, product media, logs,
# virtualenvs, and recovery trees by policy.
SOURCE_LOCAL_DIR="$LOCAL_ROOT/source-exports"
SOURCE_OFFSITE_DIR="$OFFSITE_ROOT/source-exports"
mkdir -p "$SOURCE_LOCAL_DIR" "$SOURCE_OFFSITE_DIR"
SOURCE_STAMP="$(date +%Y%m%d_%H%M%S)"
SOURCE_LOCAL="$SOURCE_LOCAL_DIR/LaifuDreams-source-$SOURCE_STAMP.zip"
SOURCE_TMP="$SOURCE_OFFSITE_DIR/.LaifuDreams-source-$SOURCE_STAMP.tmp.$$"
SOURCE_FINAL="$SOURCE_OFFSITE_DIR/LaifuDreams-source-$SOURCE_STAMP.zip"
"$SOURCE_EXPORT" --output "$SOURCE_LOCAL"
cp "$SOURCE_LOCAL" "$SOURCE_TMP"
mv "$SOURCE_TMP" "$SOURCE_FINAL"
"$PY" - "$SOURCE_LOCAL" "$SOURCE_FINAL" <<'PY'
from pathlib import Path
import hashlib, json, sys, zipfile
src, dst = Path(sys.argv[1]), Path(sys.argv[2])
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()
if sha(src) != sha(dst):
    raise SystemExit('off-site source export checksum mismatch')
with zipfile.ZipFile(dst) as z:
    names=z.namelist()
    manifests=[n for n in names if n.endswith('/EXPORT_MANIFEST.json')]
    if len(manifests) != 1:
        raise SystemExit('source export manifest missing/ambiguous')
    m=json.loads(z.read(manifests[0]))
    if m.get('secret_values_exported') is not False:
        raise SystemExit('source export does not assert secret exclusion')
    if m.get('database_rows_exported') is not False:
        raise SystemExit('source export does not assert DB-row exclusion')
print('Off-site source export verification: PASSED')
PY

# Preserve an existing offsite recovery guide.
if [ ! -e "$OFFSITE_ROOT/RECOVERY_README.txt" ] && [ ! -L "$OFFSITE_ROOT/RECOVERY_README.txt" ]; then
  if ! (set -C; cat > "$OFFSITE_ROOT/RECOVERY_README.txt" <<'TXT'
LaifuDreams off-site recovery kit

This folder intentionally separates two pieces:
1. backup-YYYYMMDD_HHMMSS/ — SQLite catalog + product preview files + manifest
2. source-exports/ — sanitized application source ZIPs created by LaifuDreams' fail-closed exporter

The source ZIP intentionally excludes secret values, live database rows, product media, logs,
virtual environments, and historical recovery trees. Credentials must be re-entered from their
original providers after a total-machine-loss recovery.

A normal recovery should restore application source first, recreate the Python environment and
required secret/config values, then restore the verified database + products from a matching
backup generation. Use the project's restore drill/check scripts before putting recovered code live.
TXT
  ); then
    echo "WARNING: Could not create the offsite recovery README." >&2
  fi
fi

# Keep 7 local source exports and 30 verified data/source generations off-site.
"$PY" - "$SOURCE_LOCAL_DIR" 7 <<'PY'
from pathlib import Path
import re, sys
root=Path(sys.argv[1]); keep=int(sys.argv[2])
pat=re.compile(r'^LaifuDreams-source-\d{8}_\d{6}\.zip$')
items=sorted((p for p in root.iterdir() if p.is_file() and pat.match(p.name)), key=lambda p:p.name)
for p in items[:-keep]: p.unlink()
PY

"$PY" - "$OFFSITE_ROOT" 30 <<'PY'
from pathlib import Path
import re, shutil, sys
root = Path(sys.argv[1]); keep = int(sys.argv[2])
pat = re.compile(r'^backup-\d{8}_\d{6}$')
items = sorted((p for p in root.iterdir() if p.is_dir() and pat.match(p.name)), key=lambda p: p.name)
for p in items[:-keep]:
    shutil.rmtree(p)
PY

"$PY" - "$SOURCE_OFFSITE_DIR" 30 <<'PY'
from pathlib import Path
import re, sys
root=Path(sys.argv[1]); keep=int(sys.argv[2])
pat=re.compile(r'^LaifuDreams-source-\d{8}_\d{6}\.zip$')
items=sorted((p for p in root.iterdir() if p.is_file() and pat.match(p.name)), key=lambda p:p.name)
for p in items[:-keep]: p.unlink()
PY

"$PY" - "$LOCAL_ROOT/offsite-status.json" "$LATEST" "$FINAL" "$OFFSITE_ROOT" "$SOURCE_FINAL" <<'PY'
from datetime import datetime, timezone
from pathlib import Path
import json, sys
out, src, dst, root, source = map(Path, sys.argv[1:])
payload = {
    'format': 1,
    'verified_at': datetime.now(timezone.utc).isoformat(),
    'source_backup': str(src),
    'offsite_backup': str(dst),
    'offsite_root': str(root),
    'source_export': str(source),
    'status': 'verified',
}
out.write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')
PY

echo "LAIFUDREAMS OFF-SITE BACKUP SUCCESS"
echo "Local source: $LATEST"
echo "Off-site: $FINAL"
echo "Source export: $SOURCE_FINAL"
