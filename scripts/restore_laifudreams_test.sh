#!/bin/bash
set -euo pipefail

APP="$HOME/Library/Application Support/LaifuDreams"
ROOT="$HOME/Library/Application Support/LaifuDreams-Backups"
LIVE_DB="$APP/data/laifudreams.db"
LIVE_PRODUCTS="$APP/static/products"
PY="$APP/.venv/bin/python"

die() { echo "ERROR: $*" >&2; exit 1; }

[ -d "$ROOT" ] || die "Backup root missing: $ROOT"
[ -x "$PY" ] || die "Virtualenv Python missing: $PY"
LATEST="$(find "$ROOT" -maxdepth 1 -type d -name 'backup-[0-9]*_[0-9]*' -print | sort | tail -1)"
[ -n "$LATEST" ] || die "No LaifuDreams backup generation found."
[ -f "$LATEST/manifest.json" ] || die "Backup manifest missing: $LATEST/manifest.json"

STAMP="$(date +%Y%m%d_%H%M%S)"
DRILL="$ROOT/restore-drills/test-$STAMP"
RUNTIME="$DRILL/runtime"
mkdir -p "$DRILL"

# Snapshot stable live catalog state BEFORE the drill. This is intentionally
# independent of the backup generation: a backup may legitimately be older than
# the current catalog. R1.3 compares live-before to live-after, never live-to-backup.
LIVE_BEFORE="$DRILL/live-before.json"
"$PY" - "$LIVE_DB" "$LIVE_PRODUCTS" "$LIVE_BEFORE" <<'PY'
from pathlib import Path
import hashlib, json, sqlite3, sys

db, products, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])

def logical_catalog(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        tables = ["categories", "products", "bundle_members", "product_slug_history"]
        result = {}
        for table in tables:
            cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
            rows = con.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            result[table] = {"columns": cols, "rows": [list(r) for r in rows]}
        return result
    finally:
        con.close()

def preview_inventory(root):
    return [
        [str(p.relative_to(root)), p.stat().st_size, p.stat().st_mtime_ns]
        for p in sorted(root.rglob("*")) if p.is_file()
    ]

payload = {"catalog": logical_catalog(db), "previews": preview_inventory(products)}
out.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")), encoding="utf-8")
PY

# Restore into an isolated drill directory only.
cp "$LATEST/laifudreams.db" "$DRILL/laifudreams.db"
cp -R "$LATEST/products" "$DRILL/products"

CHECK="$("$PY" - "$DRILL/laifudreams.db" <<'PY'
import sqlite3, sys
path = sys.argv[1]
try:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        print(con.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        con.close()
except Exception as exc:
    print(f"ERROR: {exc}")
PY
)"
[ "$CHECK" = "ok" ] || die "Restored test DB integrity failed: $CHECK"

"$PY" - "$LATEST" "$DRILL" <<'PY'
from pathlib import Path
import hashlib, json, sqlite3, sys

backup = Path(sys.argv[1])
drill = Path(sys.argv[2])
manifest = json.loads((backup / "manifest.json").read_text())

def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

if sha256(drill / "laifudreams.db") != manifest["database_sha256"]:
    raise SystemExit("Restore drill DB checksum does not match backup manifest")

con = sqlite3.connect(f"file:{drill/'laifudreams.db'}?mode=ro", uri=True)
try:
    if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise SystemExit("Restore drill database integrity check failed")
    product_rows = con.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    category_rows = con.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
    migrations = [list(r) for r in con.execute("SELECT version,name FROM schema_migrations ORDER BY version")]
finally:
    con.close()

if product_rows != manifest["product_rows"]:
    raise SystemExit("Restore drill product row count mismatch")
if category_rows != manifest["category_rows"]:
    raise SystemExit("Restore drill category row count mismatch")
if "schema_migrations" in manifest and migrations != manifest["schema_migrations"]:
    raise SystemExit("Restore drill schema history mismatch")

files = sorted(p for p in (drill / "products").rglob("*") if p.is_file())
if len(files) != manifest["preview_file_count"]:
    raise SystemExit("Restore drill preview file count mismatch")
expected = {x["path"]: x for x in manifest["preview_files"]}
for p in files:
    rel = str(p.relative_to(drill / "products"))
    if rel not in expected:
        raise SystemExit(f"Unexpected restored preview: {rel}")
    if sha256(p) != expected[rel]["sha256"]:
        raise SystemExit(f"Restored preview checksum mismatch: {rel}")

print("Restore drill database integrity: PASSED")
print("Restore drill manifest/schema verification: PASSED")
print("Restore drill preview checksums: PASSED")
PY

# Build an isolated runtime using CURRENT application code but RESTORED data.
# Nothing here points the app at the live DB or live products directory.
mkdir -p "$RUNTIME/data" "$RUNTIME/static"
cp "$APP/app.py" "$RUNTIME/app.py"
cp -R "$APP/templates" "$RUNTIME/templates"
rsync -a --exclude='products/' "$APP/static/" "$RUNTIME/static/"
cp "$DRILL/laifudreams.db" "$RUNTIME/data/laifudreams.db"
cp -R "$DRILL/products" "$RUNTIME/static/products"

[ -f "$RUNTIME/templates/home.html" ] || die "Isolated runtime missing templates/home.html"
[ -f "$RUNTIME/templates/error.html" ] || die "Isolated runtime missing templates/error.html"

"$PY" - "$RUNTIME" <<'PY'
from pathlib import Path
import importlib.util, os, sqlite3, sys

root = Path(sys.argv[1]).resolve()
# Flask resolves its default template/static roots from the import name. Because
# this is an intentionally synthetic import in an isolated recovery directory,
# make those roots explicit rather than allowing Flask to fall back to the
# finalizer's shell working directory.
os.chdir(root)
spec = importlib.util.spec_from_file_location("laifudreams_restore_drill", root / "app.py")
if spec is None or spec.loader is None:
    raise SystemExit("Unable to create isolated application import spec")
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)
mod.app.template_folder = str(root / "templates")
mod.app.static_folder = str(root / "static")
# Public smoke requests must not add analytics rows even to the isolated copy;
# the goal here is application-readiness of the restored state.
mod.ANALYTICS_RECORDING_ENABLED = False
client = mod.app.test_client()
for path in ("/health", "/", "/shop"):
    r = client.get(path)
    if r.status_code != 200:
        raise SystemExit(f"Restored app smoke failed: {path} -> {r.status_code}")
con = sqlite3.connect(root / "data" / "laifudreams.db")
try:
    row = con.execute("SELECT slug FROM products WHERE published=1 ORDER BY id LIMIT 1").fetchone()
finally:
    con.close()
if row:
    path = "/product/" + row[0]
    r = client.get(path)
    if r.status_code != 200:
        raise SystemExit(f"Restored product smoke failed: {path} -> {r.status_code}")
print("Restored application import/schema gate: PASSED")
print("Restored application public smoke: PASSED")
PY

# Compare live stable state AFTER the drill with the BEFORE snapshot. We do not
# compare live to the backup; legitimate catalog changes since backup are valid.
"$PY" - "$LIVE_DB" "$LIVE_PRODUCTS" "$LIVE_BEFORE" <<'PY'
from pathlib import Path
import json, sqlite3, sys

db, products, before_path = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
before = json.loads(before_path.read_text(encoding="utf-8"))

def logical_catalog(path):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        result = {}
        for table in ("categories", "products", "bundle_members", "product_slug_history"):
            cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
            rows = con.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
            result[table] = {"columns": cols, "rows": [list(r) for r in rows]}
        return result
    finally:
        con.close()

def preview_inventory(root):
    return [[str(p.relative_to(root)), p.stat().st_size, p.stat().st_mtime_ns]
            for p in sorted(root.rglob("*")) if p.is_file()]

after = {"catalog": logical_catalog(db), "previews": preview_inventory(products)}
if after != before:
    raise SystemExit("Live catalog/previews changed during restore drill")
print("Live catalog/previews unchanged during drill: VERIFIED")
PY

echo "LAIFUDREAMS RESTORE DRILL SUCCESS"
echo "Source backup: $LATEST"
echo "Test restore: $DRILL"
