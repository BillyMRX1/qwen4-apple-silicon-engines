#!/bin/bash
# Resume the V2 benchmark from its last checkpoint (the completed raw results) and run everything that remains.
#   * detaches itself (survives closing the terminal); one instance at a time (lock)
#   * keeps the Mac awake with caffeinate for exactly as long as it runs
#   * every experiment runs in a guarded session (production stopped/restored around it)
#   * on completion, failure or interruption: recovers any interrupted session, makes sure production is up and
#     healthy, and regenerates the report tables
# usage: v2/scripts/resume.sh            (status: v2/scripts/resume.sh --status; stop: v2/scripts/resume.sh --stop)
set -u
V2="$(cd "$(dirname "$0")/.." && pwd)"
PY="${BENCH_PY:-$HOME/AI/models/_benchmarks/local-llm-bench/.venv/bin/python}"
ANALYSIS_PY="$V2/../.venv-analysis/bin/python"
WORK="$("$PY" -c "import sys;sys.path.insert(0,'$V2/harness');from common import work_dir;print(work_dir())")"
LOG="$WORK/resume.log"
LOCK="$WORK/resume.lock"

case "${1:-}" in
  --status)
    [ -f "$LOCK" ] && kill -0 "$(cat "$LOCK")" 2>/dev/null && echo "running (pid $(cat "$LOCK")); log: $LOG" || echo "not running"
    (cd "$V2" && "$PY" harness/queue.py status); exit 0 ;;
  --stop)   # graceful: the current session tears down and restores production; nothing further starts
    [ -f "$LOCK" ] && kill -TERM "$(cat "$LOCK")" 2>/dev/null && echo "stop requested; the current session will restore production" || echo "not running"
    exit 0 ;;
  --foreground) ;;
  *)
    if [ -f "$LOCK" ] && kill -0 "$(cat "$LOCK")" 2>/dev/null; then echo "already running (pid $(cat "$LOCK")); log: $LOG"; exit 1; fi
    nohup "$0" --foreground >>"$LOG" 2>&1 </dev/null &
    echo "resumed in the background (pid $!); log: $LOG"
    echo "status: $0 --status    stop: $0 --stop"
    exit 0 ;;
esac

echo $$ > "$LOCK"
caffeinate -ims -w $$ &          # keep the Mac awake while this process lives (no display wake needed)
CHILD=""

restore_production() {
  local state="$WORK/sessions/ACTIVE.json"
  if [ -f "$state" ]; then
    echo "[$(date +%T)] recovering interrupted session state"
    "$PY" "$V2/harness/guardian.py" "$state" --recover || true
  fi
  local start port
  start="$("$PY" -c "import sys;sys.path.insert(0,'$V2/harness');from common import load_local;print(load_local().get('production',{}).get('start',''))")"
  port="$("$PY" -c "import sys;sys.path.insert(0,'$V2/harness');from common import load_local;print(load_local().get('production',{}).get('port',0))")"
  if [ -n "$start" ] && ! lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "[$(date +%T)] production not listening; starting it"
    sh -c "$start" || true
  fi
  if [ -n "$start" ]; then
    curl -sf -m10 -o /dev/null "http://127.0.0.1:$port/health" && echo "[$(date +%T)] production healthy on :$port" \
      || echo "[$(date +%T)] WARNING: production health check failed on :$port"
  fi
}

finish() {
  local rc=$?
  trap - EXIT INT TERM
  if [ -n "$CHILD" ] && kill -0 "$CHILD" 2>/dev/null; then
    kill -TERM "$CHILD" 2>/dev/null          # queue -> session: graceful teardown + production restore
    for _ in $(seq 1 180); do kill -0 "$CHILD" 2>/dev/null || break; sleep 2; done
  fi
  pkill -TERM -f "$V2/harness/session.py" 2>/dev/null
  for _ in $(seq 1 90); do pgrep -f "$V2/harness/session.py" >/dev/null || break; sleep 2; done   # let teardown finish
  restore_production
  [ -x "$ANALYSIS_PY" ] && (cd "$V2/.." && "$ANALYSIS_PY" v2/harness/report.py >/dev/null 2>&1 && echo "[$(date +%T)] report tables regenerated")
  rm -f "$LOCK"
  echo "[$(date +%T)] resume.sh finished (exit $rc)"
}
trap finish EXIT
trap 'echo "[$(date +%T)] stop requested"; exit 143' INT TERM

echo "[$(date +%T)] ===== resume started (pid $$) ====="
(cd "$V2" && "$PY" harness/queue.py status)
cd "$V2" && "$PY" harness/queue.py run &
CHILD=$!
wait "$CHILD"
