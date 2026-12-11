"""Detached watchdog that guarantees production is restored if an experiment session dies.

session.py writes a state file (work/sessions/ACTIVE.json) before stopping production and deletes it only after
production is back. This guardian runs in its own process group, polls the session PID, and if the session
disappears while the state file still exists (crash, SIGKILL, closed terminal, interrupted battery), it:
  1. kills every process listening on the engine port and the engine's process group,
  2. waits until the port is free (so two large models are never resident),
  3. runs the production start command and checks health (retrying),
  4. records what it did in work/sessions/guardian.log and removes the state file.

usage: python harness/guardian.py STATE_FILE        (started by session.py; also safe to run by hand: `--recover`)
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import pids_on_port, server_pids  # noqa: E402


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def log(state_file: Path, msg: str):
    with open(state_file.parent / "guardian.log", "a") as f:
        f.write(f"{time.strftime('%F %T')} {msg}\n")


def recover(state_file: Path, st: dict, reason: str) -> bool:
    log(state_file, f"RECOVER ({reason}) config={st.get('config')} engine_port={st.get('engine_port')}")
    port = st.get("engine_port")
    for _ in range(3):
        for pid in (server_pids(port) if port else []):
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        if st.get("engine_pgid"):
            try:
                os.killpg(int(st["engine_pgid"]), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        time.sleep(2)
        if not port or not pids_on_port(port):
            break
    if port and pids_on_port(port):
        log(state_file, "WARNING: engine port still busy; not starting production to avoid two resident models")
        return False
    prod = st.get("production", {})
    ok = False
    for attempt in range(3):
        if pids_on_port(prod.get("port", 0)):
            ok = True
            break
        r = subprocess.run(prod["start"], shell=True, capture_output=True, text=True, timeout=900,
                           stdin=subprocess.DEVNULL)
        log(state_file, f"production start attempt {attempt + 1}: rc={r.returncode} {r.stdout.strip()[-120:]}")
        time.sleep(2)
        ok = bool(pids_on_port(prod.get("port", 0)))
        if ok:
            break
    log(state_file, f"production restored={ok}")
    if ok:
        state_file.unlink(missing_ok=True)
    return ok


def main():
    state_file = Path(sys.argv[1])
    if "--recover" in sys.argv:
        if state_file.exists():
            st = json.loads(state_file.read_text())
            if not alive(int(st.get("session_pid", 0) or 0)):
                sys.exit(0 if recover(state_file, st, "manual/stale") else 1)
            print("session still alive; not recovering")
        sys.exit(0)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    while state_file.exists():
        st = json.loads(state_file.read_text())
        if not alive(int(st["session_pid"])):
            time.sleep(3)              # let a dying session finish its own teardown first
            if state_file.exists():
                recover(state_file, json.loads(state_file.read_text()), "session process gone")
            return
        time.sleep(2)


if __name__ == "__main__":
    main()
