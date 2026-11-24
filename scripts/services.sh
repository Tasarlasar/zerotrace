#!/usr/bin/env bash
# Start or stop the API (:8000) and the web UI (:5173) in the background.
#   scripts/services.sh start [api|web]|stop|status
# Logs and pid files go to ${ZT_RUN_DIR:-/tmp/zerotrace-run}.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN="${ZT_RUN_DIR:-/tmp/zerotrace-run}"
mkdir -p "$RUN"

start_one() {  # name, workdir, command...
  local name="$1" dir="$2"; shift 2
  if [ -f "$RUN/$name.pid" ] && kill -0 "$(cat "$RUN/$name.pid")" 2>/dev/null; then
    echo "$name already running (pid $(cat "$RUN/$name.pid"))"; return
  fi
  ( cd "$dir" && nohup "$@" > "$RUN/$name.log" 2>&1 & echo $! > "$RUN/$name.pid" )
  echo "$name started (pid $(cat "$RUN/$name.pid")), log $RUN/$name.log"
}

stop_one() {
  local name="$1"
  if [ -f "$RUN/$name.pid" ]; then
    pkill -P "$(cat "$RUN/$name.pid")" 2>/dev/null; kill "$(cat "$RUN/$name.pid")" 2>/dev/null
    rm -f "$RUN/$name.pid"; echo "$name stopped"
  else
    echo "$name not running"
  fi
}

case "${1:-}" in
  start)
    WHICH="${2:-all}"
    [ "$WHICH" != web ] && start_one api "$ROOT/backend" .venv/bin/uvicorn zerotrace.api.main:app --port 8000
    [ "$WHICH" != api ] && start_one web "$ROOT/frontend" npm run dev -- --port 5173 --strictPort
    true ;;
  stop)
    WHICH="${2:-all}"
    [ "$WHICH" != api ] && stop_one web
    [ "$WHICH" != web ] && stop_one api
    true ;;
  status)
    for n in api web; do
      if [ -f "$RUN/$n.pid" ] && kill -0 "$(cat "$RUN/$n.pid")" 2>/dev/null; then echo "$n running"; else echo "$n stopped"; fi
    done ;;
  *) echo "usage: $0 start|stop|status"; exit 2 ;;
esac
