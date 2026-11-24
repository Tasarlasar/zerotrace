#!/usr/bin/env bash
# Endless demo loop: restore a clean database snapshot, restart the API, then feed both scenarios
# through the API one complaint at a time so the dashboard visibly fills with incidents. Repeat.
#   scripts/demo_loop.sh [--once]
# Environment: DEMO_SPEED seconds between complaints (default 3), DEMO_HOLD seconds to leave the finished
# state on screen before the next round (default 45), DEMO_SCENARIO s1|s2|all (default all).
# Run `make prepare` first. Ctrl-C stops the loop; `make stop` stops the API and UI.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DB="$ROOT/data/zerotrace.db"
BASE="$ROOT/data/zerotrace.baseline.db"
PY="$ROOT/backend/.venv/bin/python"
SPEED="${DEMO_SPEED:-3}"
HOLD="${DEMO_HOLD:-45}"
SCEN="${DEMO_SCENARIO:-all}"
ONCE=0; [ "${1:-}" = "--once" ] && ONCE=1

[ -f "$DB" ] || { echo "No database at $DB. Run 'make prepare' first."; exit 1; }
trap 'echo; echo "demo loop stopped"; exit 0' INT TERM

wait_api() {
  for _ in $(seq 1 40); do
    curl -fs -o /dev/null "http://127.0.0.1:8000/docs" && return 0
    sleep 0.5
  done
  echo "API did not become ready, see /tmp/zerotrace-run/api.log"; return 1
}

bash "$ROOT/scripts/services.sh" stop >/dev/null 2>&1
if [ ! -f "$BASE" ]; then
  # Snapshot the freshly prepared database, folding any WAL file into it first.
  "$PY" - "$DB" "$BASE" <<'EOF'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); src.execute("PRAGMA wal_checkpoint(TRUNCATE)")
dst = sqlite3.connect(sys.argv[2]); src.backup(dst); dst.close(); src.close()
EOF
  echo "baseline snapshot saved: $BASE"
fi

round=0
while true; do
  round=$((round + 1))
  echo "=== demo round $round: restoring clean database ==="
  bash "$ROOT/scripts/services.sh" stop api >/dev/null 2>&1
  rm -f "$DB" "$DB-wal" "$DB-shm"
  cp "$BASE" "$DB"
  bash "$ROOT/scripts/services.sh" start >/dev/null
  wait_api || exit 1
  echo "UI http://localhost:5173  (log in as qm / csa / qi, password ChangeMe-demo1)"
  "$PY" "$ROOT/scripts/demo_replay.py" --scenario "$SCEN" --speed "$SPEED"
  [ "$ONCE" = 1 ] && { echo "round finished; services left running"; exit 0; }
  echo "--- holding finished state for ${HOLD}s, then resetting (Ctrl-C to stop) ---"
  sleep "$HOLD"
done
