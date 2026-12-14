#!/bin/bash
set -euo pipefail
APP="$(cd "$(dirname "$0")/.." && pwd)"
PY="$APP/.venv/bin/python"
[ -x "$PY" ] || { echo "ERROR: missing app virtualenv Python: $PY" >&2; exit 1; }
exec "$PY" "$APP/scripts/export_source.py" --app-root "$APP" "$@"
