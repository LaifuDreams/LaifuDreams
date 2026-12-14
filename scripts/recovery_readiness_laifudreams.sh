#!/bin/bash
set -euo pipefail
APP="$HOME/Library/Application Support/LaifuDreams"
LOCAL_ROOT="$HOME/Library/Application Support/LaifuDreams-Backups"
USB_ROOT="/Volumes/BACKUP/LaifuDreams-Backups"
ROOT_FILE="$LOCAL_ROOT/offsite-root.txt"
DB="$APP/data/laifudreams.db"
PY="$APP/.venv/bin/python"

die() { echo "ERROR: $*" >&2; exit 1; }
[ -x "$PY" ] || die "Virtualenv Python missing"
[ -f "$DB" ] || die "Live DB missing"
[ -f "$ROOT_FILE" ] || die "Off-site destination is not configured"

echo "=============================================="
echo " LaifuDreams Recovery Readiness"
echo "=============================================="

"$PY" - "$DB" <<'PY'
import sqlite3, sys
path=sys.argv[1]
con=sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
try:
    integrity=con.execute('PRAGMA integrity_check').fetchone()[0]
    journal=con.execute('PRAGMA journal_mode').fetchone()[0].lower()
    version=con.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0]
finally:
    con.close()
if integrity != 'ok': raise SystemExit('live DB integrity_check failed')
if journal != 'wal': raise SystemExit(f'live DB journal_mode is {journal}, expected wal')
if version != 11: raise SystemExit(f'live schema is v{version}, expected v11')
print('Live DB integrity/WAL/schema v11: PASSED')
PY

LATEST_LOCAL="$(find "$LOCAL_ROOT" -maxdepth 1 -type d -name 'backup-[0-9]*_[0-9]*' -print | sort | tail -1)"
[ -n "$LATEST_LOCAL" ] || die "No local backup generation found"

OFFSITE_ROOT="$("$PY" - "$ROOT_FILE" <<'PY'
from pathlib import Path
import sys
raw=Path(sys.argv[1]).read_text(encoding='utf-8').strip()
if not raw: raise SystemExit('offsite-root.txt is empty')
print(str(Path(raw).expanduser()))
PY
)"
[ -d "$OFFSITE_ROOT" ] || die "Off-site root unavailable: $OFFSITE_ROOT"
LATEST_OFFSITE="$(find "$OFFSITE_ROOT" -maxdepth 1 -type d -name 'backup-[0-9]*_[0-9]*' -print | sort | tail -1)"
[ -n "$LATEST_OFFSITE" ] || die "No off-site backup generation found"
SOURCE_OFFSITE_DIR="$OFFSITE_ROOT/source-exports"
LATEST_SOURCE="$(find "$SOURCE_OFFSITE_DIR" -maxdepth 1 -type f -name 'LaifuDreams-source-[0-9]*_[0-9]*.zip' -print 2>/dev/null | sort | tail -1 || true)"
[ -n "$LATEST_SOURCE" ] || die "No off-site source export found"

"$PY" - "$LATEST_LOCAL" "$LATEST_OFFSITE" <<'PY'
from datetime import datetime, timezone
from pathlib import Path
import hashlib, json, sqlite3, sys
local, offsite = Path(sys.argv[1]), Path(sys.argv[2])

def verify(root, max_age_hours):
    m=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    if m.get('format') != 2: raise SystemExit(f'{root}: manifest format != 2')
    db=root/m.get('database','laifudreams.db')
    h=hashlib.sha256(db.read_bytes()).hexdigest()
    if h != m.get('database_sha256'): raise SystemExit(f'{root}: DB checksum mismatch')
    con=sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=5)
    try:
        if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise SystemExit(f'{root}: DB integrity failed')
    finally:
        con.close()
    # Folder timestamp is authoritative for our generation naming scheme.
    name=root.name
    now=datetime.now().astimezone()
    dt=datetime.strptime(name, 'backup-%Y%m%d_%H%M%S').replace(tzinfo=now.tzinfo)
    age=(now-dt).total_seconds()/3600
    if age > max_age_hours:
        raise SystemExit(f'{root}: backup is {age:.1f}h old; limit is {max_age_hours}h')
    return age

local_age=verify(local, 36)
offsite_age=verify(offsite, 36)
print(f'Latest local backup verified/fresh ({local_age:.1f}h): PASSED')
print(f'Latest off-site backup verified/fresh ({offsite_age:.1f}h): PASSED')
PY

"$PY" - "$LATEST_SOURCE" <<'PY'
from datetime import datetime
from pathlib import Path
import json, re, sys, zipfile
p=Path(sys.argv[1])
m=re.match(r'^LaifuDreams-source-(\d{8}_\d{6})\.zip$', p.name)
if not m: raise SystemExit('source export filename is invalid')
now=datetime.now().astimezone(); dt=datetime.strptime(m.group(1),'%Y%m%d_%H%M%S').replace(tzinfo=now.tzinfo)
age=(now-dt).total_seconds()/3600
if age > 36: raise SystemExit(f'latest source export is {age:.1f}h old; limit is 36h')
with zipfile.ZipFile(p) as z:
    manifests=[n for n in z.namelist() if n.endswith('/EXPORT_MANIFEST.json')]
    if len(manifests)!=1: raise SystemExit('source export manifest missing/ambiguous')
    meta=json.loads(z.read(manifests[0]))
    if meta.get('secret_values_exported') is not False: raise SystemExit('source export secret-exclusion assertion failed')
    if meta.get('database_rows_exported') is not False: raise SystemExit('source export DB-row-exclusion assertion failed')
print(f'Off-site sanitized source export verified/fresh ({age:.1f}h): PASSED')
PY

if mount | grep -Fq "on /Volumes/BACKUP "; then
  LATEST_USB="$(find "$USB_ROOT" -maxdepth 1 -type d -name 'backup-[0-9]*_[0-9]*' -print | sort | tail -1)"
  [ -n "$LATEST_USB" ] || die "USB is mounted but contains no backup generation"
  "$PY" - "$LATEST_USB" <<'PY'
from pathlib import Path
import hashlib, json, sqlite3, sys
root=Path(sys.argv[1]); m=json.loads((root/'manifest.json').read_text(encoding='utf-8'))
db=root/m.get('database','laifudreams.db')
if hashlib.sha256(db.read_bytes()).hexdigest() != m.get('database_sha256'):
    raise SystemExit('USB DB checksum mismatch')
con=sqlite3.connect(f'file:{db}?mode=ro', uri=True, timeout=5)
try:
    if con.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
        raise SystemExit('USB DB integrity failed')
finally:
    con.close()
print('Mounted USB backup verification: PASSED')
PY
else
  echo "Mounted USB backup verification: WARNING (USB not mounted; off-site backup remains available)"
fi

LATEST_DRILL="$(find "$LOCAL_ROOT/restore-drills" -maxdepth 1 -type d -name 'test-[0-9]*_[0-9]*' -print 2>/dev/null | sort | tail -1 || true)"
[ -n "$LATEST_DRILL" ] || die "No restore drill found"
"$PY" - "$LATEST_DRILL" <<'PY'
from datetime import datetime, timezone
from pathlib import Path
import sys
p=Path(sys.argv[1])
now=datetime.now().astimezone()
dt=datetime.strptime(p.name, 'test-%Y%m%d_%H%M%S').replace(tzinfo=now.tzinfo)
age=(now-dt).total_seconds()/86400
if age > 30:
    raise SystemExit(f'latest restore drill is {age:.1f} days old; limit is 30 days')
for required in ('laifudreams.db','runtime/app.py','runtime/templates/home.html'):
    if not (p/required).is_file(): raise SystemExit(f'restore drill artifact missing: {required}')
print(f'Restore drill recency/artifacts ({age:.1f}d): PASSED')
PY

[ -f "$LOCAL_ROOT/offsite-status.json" ] || die "Off-site status file missing"
"$PY" - "$LOCAL_ROOT/offsite-status.json" <<'PY'
import json, sys
m=json.load(open(sys.argv[1]))
if m.get('status') != 'verified': raise SystemExit('off-site status is not verified')
print('Off-site status record: PASSED')
PY

echo
echo "LAIFUDREAMS RECOVERY READINESS: PASSED"
