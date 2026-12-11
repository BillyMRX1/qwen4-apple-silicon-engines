#!/bin/bash
# Phase 3 on selected configurations: quality (public + private core when available), Track C Pi agent tasks,
# sustained long generation and (optionally) the upstream-conditions workloads, in one session per configuration.
# usage: scripts/phase3.sh PYTHON "quality agent longgen upstream" CONFIG [CONFIG ...]
set -u
cd "$(dirname "$0")/.."
PY="$1"; WHAT="$2"; shift 2
SETS="public"; [ -d private/llb ] && SETS="public,core"
for cfg in "$@"; do
  CMDS=()
  [[ " $WHAT " == *" quality "* ]]  && CMDS+=("$PY harness/quality.py {CONFIG} --sets $SETS --reps 2")
  [[ " $WHAT " == *" agent "* ]]    && CMDS+=("$PY harness/agent.py {CONFIG} --tasks small,medium,diagnose,retrieval --reps 3")
  [[ " $WHAT " == *" longgen "* ]]  && CMDS+=("$PY harness/perf.py {CONFIG} --suite longgen")
  [[ " $WHAT " == *" upstream "* ]] && CMDS+=("$PY harness/upstream.py {CONFIG}")
  ARGS=(); for c in "${CMDS[@]}"; do ARGS+=(--cmd "$c"); done
  for attempt in 1 2 3 4 5 6; do
    "$PY" harness/session.py "$cfg" "${ARGS[@]}" && break
    echo "[$(date +%T)] session $cfg failed or preflight busy (attempt $attempt); retrying in 120 s"; sleep 120
  done
done
echo "[$(date +%T)] phase 3 done ($WHAT): $*"
