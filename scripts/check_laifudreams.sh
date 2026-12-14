#!/bin/bash
set -euo pipefail
APP="${LAIFUDREAMS_APP_ROOT:-$HOME/Library/Application Support/LaifuDreams}"
exec "$APP/.venv/bin/python" "$APP/scripts/test_laifudreams.py" \
  --app-root "$APP" \
  --live-url "${LAIFUDREAMS_LOCAL_URL:-http://127.0.0.1:5071}" \
  "$@"
