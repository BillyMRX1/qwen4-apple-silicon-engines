#!/bin/bash
# Track A: every configuration that runs the production target weights (unsloth UD-Q8_K_XL), one at a time.
# Each session stops production (if configured), runs the engine, tears it down and restores production.
# usage: scripts/track_a.sh [PYTHON]   (PYTHON needs `tokenizers`; Python >= 3.11)
set -u
cd "$(dirname "$0")/.."
PY="${1:-python3}"
run() {  # run CONFIG "PERF ARGS": retries while the preflight reports active jobs
  for attempt in 1 2 3 4 5 6 7 8 9 10; do
    "$PY" harness/session.py "$1" --perf "$2" && return 0
    echo "[$(date +%T)] session $1 failed or preflight busy (attempt $attempt); retrying in 120 s"; sleep 120
  done
  echo "[$(date +%T)] giving up on $1"
}
DEC="--suite decode --reps 3"
GRE="--suite decode --reps 1 --sampling greedy"
DEP="--suite depth --reps 3 --warm 2"
for cfg in splash-incoai llama-up-mtp; do run $cfg "$DEC"; run $cfg "$GRE"; run $cfg "$DEP"; done
run llama-up-nospec "$DEC"; run llama-up-nospec "$GRE"; run llama-up-nospec "--suite depth --reps 1 --warm 1"
for cfg in llama-up-dflash2-incoai llama-up-dflash2-incoai-prob llama-up-dflash2-radixark splash-radixark; do
  run $cfg "$DEC"; run $cfg "$GRE"; done
run splash-incoai-bf16kv "$DEC"; run splash-incoai-bf16kv "--suite depth --reps 2 --warm 1"
run llama-prod-mtp "$DEC"
echo "[$(date +%T)] track A done"
