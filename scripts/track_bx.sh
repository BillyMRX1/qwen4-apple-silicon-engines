#!/bin/bash
# Tracks B (8-bit-class engine formats) and X (maximum experimental speed, 4-bit class).
# Each engine is qualified first (harness/qualify.py); workloads run only if it qualifies, in the same session.
# usage: scripts/track_bx.sh PYTHON CONFIG [CONFIG ...]
set -u
cd "$(dirname "$0")/.."
PY="$1"; shift
for cfg in "$@"; do
  for attempt in 1 2 3 4 5 6; do
    "$PY" harness/session.py "$cfg" \
      --cmd "$PY harness/qualify.py {CONFIG} && $PY harness/perf.py {CONFIG} --suite decode --reps 3 && $PY harness/perf.py {CONFIG} --suite decode --reps 1 --sampling greedy && $PY harness/perf.py {CONFIG} --suite depth --reps 3 --warm 2" \
      && break
    echo "[$(date +%T)] session $cfg failed or preflight busy (attempt $attempt); retrying in 120 s"; sleep 120
  done
done
echo "[$(date +%T)] track B/X done: $*"
