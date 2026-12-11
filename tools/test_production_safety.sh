#!/bin/bash
# Verify that production is restored after every way an experiment session can end.
# Uses the stand-in `dummy` engine (no model) so only the stop/restore machinery is exercised; the production
# stop/start itself is real. usage: tools/test_production_safety.sh PYTHON
set -u
cd "$(dirname "$0")/.."
PY="$1"
PROD_PORT=$("$PY" -c "import sys;sys.path.insert(0,'harness');from common import load_local;print(load_local()['production']['port'])")
STATE=$("$PY" -c "import sys;sys.path.insert(0,'harness');from common import work_dir;print(work_dir()/'sessions'/'ACTIVE.json')")
LOGD=$("$PY" -c "import sys;sys.path.insert(0,'harness');from common import work_dir;print(work_dir())")/safety; mkdir -p "$LOGD"
pass=0; fail=0
: > "$(dirname "$STATE")/guardian.log.4b"
check() {  # NAME
  sleep "${2:-3}"
  local ok=1 why=""
  lsof -nP -iTCP:$PROD_PORT -sTCP:LISTEN >/dev/null 2>&1 || { ok=0; why+=" production-not-listening"; }
  curl -sf -m5 -o /dev/null "http://127.0.0.1:$PROD_PORT/health" || { ok=0; why+=" production-unhealthy"; }
  lsof -nP -iTCP:18699 -sTCP:LISTEN >/dev/null 2>&1 && { ok=0; why+=" engine-port-busy"; }
  [ -e "$STATE" ] && { ok=0; why+=" state-file-left"; }
  pgrep -f "harness/guardian.py" >/dev/null && { ok=0; why+=" guardian-lingering"; }
  if [ $ok = 1 ]; then echo "PASS  $1"; pass=$((pass+1)); else echo "FAIL  $1:$why"; fail=$((fail+1)); fi
}
wait_engine() { for _ in $(seq 1 60); do lsof -nP -iTCP:18699 -sTCP:LISTEN >/dev/null 2>&1 && return 0; sleep 0.5; done; return 1; }

"$PY" harness/session.py dummy --cmd "sleep 1" > "$LOGD"/asl-safety-1.log 2>&1;              check "1 successful session"
"$PY" harness/session.py dummy --cmd "false" > "$LOGD"/asl-safety-2.log 2>&1;                 check "2 failed workload (non-zero exit)"
"$PY" harness/session.py dummy --cmd 'kill -9 $(lsof -tnP -iTCP:18699 -sTCP:LISTEN); sleep 1; false' \
  > "$LOGD"/asl-safety-3.log 2>&1;                                                              check "3 engine crash (SIGKILL engine)"
"$PY" harness/session.py dummy --cmd "sleep 120" > "$LOGD"/asl-safety-4.log 2>&1 & S=$!
wait_engine; sleep 1; kill -TERM $S; wait $S 2>/dev/null;                                   check "4 session interrupted (SIGTERM)"
"$PY" harness/session.py dummy --cmd "sleep 120" > "$LOGD"/asl-safety-4b.log 2>&1 & S=$!
wait_engine; sleep 1; kill -TERM $S; sleep 1.5; kill -TERM $S 2>/dev/null; sleep 2; kill -INT $S 2>/dev/null
wait $S 2>/dev/null;                                                                          check "4b repeated signals during teardown (no guardian needed)"
grep -q "RECOVER" "$(dirname "$STATE")/guardian.log.4b" 2>/dev/null && echo "      note: guardian intervened"
"$PY" harness/session.py dummy --cmd "sleep 120" > "$LOGD"/asl-safety-5.log 2>&1 & S=$!
wait_engine; sleep 1; kill -INT $S; wait $S 2>/dev/null;                                    check "5 session interrupted (SIGINT / Ctrl-C)"
"$PY" harness/session.py dummy --cmd "sleep 120" > "$LOGD"/asl-safety-6.log 2>&1 & S=$!
wait_engine; sleep 1; kill -9 $S; pkill -9 -f "sleep 120"; wait $S 2>/dev/null;             check "6 session killed (SIGKILL): guardian restores" 25
"$PY" harness/session.py dummy --cmd "sleep 120" > "$LOGD"/asl-safety-7.log 2>&1 & S=$!
wait_engine; sleep 1; pkill -9 -f "harness/guardian.py"; kill -9 $S; pkill -9 -f "sleep 120"; wait $S 2>/dev/null
sleep 2; echo "      (session and guardian both killed; production stays down until the next session or manual recovery)"
"$PY" harness/session.py dummy --cmd "sleep 1" > "$LOGD"/asl-safety-8.log 2>&1;              check "7 stale state recovered by the next session"
echo "passed $pass, failed $fail"
[ $fail = 0 ]
