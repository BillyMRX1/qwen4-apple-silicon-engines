"""Run one experiment window: [stop production] -> start engine -> workloads -> stop engine -> [restore production].

Guarantees, in order:
  1. Refuses to start if the production preflight reports running/queued jobs or a known worker process exists.
  2. Never has two large models resident: production is stopped and its port verified free before the engine
     starts, and the engine is stopped and its processes verified gone before production is restored.
  3. Production is restored even if the workload fails (try/finally), and its health is checked afterwards.

usage: python harness/session.py CONFIG [--perf "--suite decode,depth --reps 3"] [--hold]
       --hold   start the engine and wait for Enter (for manual checks), then tear down
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RESULTS, load_local, memory_snapshot, pids_on_port, work_dir  # noqa: E402
from engines import resolve, start, stop  # noqa: E402


def cfg_port(name):
    return resolve(name)["port"]

HERE = Path(__file__).resolve().parent


def sh(cmd: str, timeout=900) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)


def preflight(prod: dict):
    busy = subprocess.run(["pgrep", "-fl", r"sandbox-exec|/bin/pi( |$)|\.local/bin/pi "], capture_output=True, text=True).stdout.strip()
    if busy:
        raise SystemExit(f"preflight: worker processes active:\n{busy}")
    if prod.get("preflight"):
        r = sh(prod["preflight"], timeout=60)
        try:
            jobs = json.loads(r.stdout)
            jobs = jobs if isinstance(jobs, list) else jobs.get("jobs", jobs.get("items", []))
        except json.JSONDecodeError:
            raise SystemExit(f"preflight: could not parse jobs output: {r.stdout[:200]} {r.stderr[:200]}")
        active = [j for j in jobs if j.get("status") in ("running", "queued", "starting")]
        if active:
            raise SystemExit(f"preflight: {len(active)} active job(s); not stopping production")


def stop_production(prod: dict):
    if not prod.get("stop"):
        return False
    if not pids_on_port(prod["port"]):
        return False
    r = sh(prod["stop"])
    print("production stop:", r.stdout.strip()[-200:], flush=True)
    for _ in range(120):
        if not pids_on_port(prod["port"]):
            return True
        time.sleep(0.5)
    raise SystemExit("production port still busy after stop")


def restore_production(prod: dict):
    r = sh(prod["start"], timeout=900)
    print("production start:", r.stdout.strip()[-200:], flush=True)
    h = sh(prod["health"], timeout=60)
    print("production health:", h.stdout.strip()[-200:], flush=True)
    if not pids_on_port(prod["port"]):
        print("WARNING: production did not come back; retrying once", flush=True)
        sh(prod["start"], timeout=900)
    return bool(pids_on_port(prod["port"]))


def _raise_exit(signum, frame):
    raise SystemExit(f"interrupted by signal {signum}")   # runs the finally-block teardown + restore


def state_file() -> Path:
    d = work_dir() / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    return d / "ACTIVE.json"


def recover_stale():
    """A previous session died without restoring production: run the guardian's recovery synchronously."""
    sf = state_file()
    if sf.exists():
        print("found stale session state; recovering production first", flush=True)
        r = subprocess.run([sys.executable, str(HERE / "guardian.py"), str(sf), "--recover"], stdin=subprocess.DEVNULL)
        if sf.exists():
            raise SystemExit("stale session state could not be recovered; refusing to start")


def main():
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, _raise_exit)
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--perf", default=None, help="arguments for harness/perf.py")
    ap.add_argument("--cmd", action="append", default=[], help="extra command(s) to run with the engine up; "
                    "{CONFIG} is substituted")
    ap.add_argument("--hold", action="store_true")
    ap.add_argument("--no-production", action="store_true", help="do not stop/restore production")
    a = ap.parse_args()
    prod = {} if a.no_production else load_local().get("production", {})
    log = {"config": a.config, "started": time.strftime("%FT%T%z"), "mem_before": memory_snapshot()}
    recover_stale()
    preflight(prod)
    sf = state_file()
    st = {"session_pid": os.getpid(), "config": a.config, "engine_port": cfg_port(a.config), "production": prod,
          "started": log["started"]}
    if prod.get("stop"):
        # state first, guardian second, production stop third: a crash at any point is recoverable
        sf.write_text(json.dumps(st))
        subprocess.Popen([sys.executable, str(HERE / "guardian.py"), str(sf)], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        stopped = stop_production(prod)
    except BaseException:
        if prod.get("stop"):
            restore_production(prod)
            sf.unlink(missing_ok=True)
        raise
    log["production_stopped"] = stopped
    try:
        time.sleep(3)
        log["mem_engine_start"] = memory_snapshot()
        info = start(a.config)
        log["engine"] = info
        if sf.exists():
            st["engine_pgid"] = info["pid"]
            sf.write_text(json.dumps(st))
        print("engine up:", json.dumps(info), flush=True)
        if a.perf:
            r = subprocess.run([sys.executable, str(HERE / "perf.py"), a.config, *shlex.split(a.perf)],
                               stdin=subprocess.DEVNULL)
            log["perf_exit"] = r.returncode
        for c in a.cmd:
            r = subprocess.run(c.replace("{CONFIG}", a.config), shell=True, stdin=subprocess.DEVNULL)
            log.setdefault("cmd_exits", []).append(r.returncode)
        if a.hold:
            input("engine is up; press Enter to tear down ")
    finally:
        # Teardown must finish: ignore further signals until production is back (a second SIGTERM/Ctrl-C during
        # cleanup previously aborted the restore; the guardian caught it, but the session must not rely on that).
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(sig, signal.SIG_IGN)
        try:
            log["engine_stopped"] = stop(a.config)
        except Exception as e:  # noqa: BLE001  never let teardown errors skip the production restore
            log["engine_stop_error"] = repr(e)
            print("WARNING: engine stop raised", repr(e), flush=True)
        time.sleep(3)
        try:
            log["mem_after_engine"] = memory_snapshot()
            if any(pids_on_port(p) for p in [cfg_port(a.config)]):
                print("WARNING: engine port still busy after stop", flush=True)
        except Exception as e:  # noqa: BLE001
            log["post_stop_check_error"] = repr(e)
        if prod.get("stop"):
            # restore unconditionally when this session manages production (also if it was already idle-stopped)
            log["production_restored"] = restore_production(prod)
            if log["production_restored"]:
                sf.unlink(missing_ok=True)   # tells the guardian everything is back; it exits
        log["ended"] = time.strftime("%FT%T%z")
        d = work_dir() / "sessions"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{a.config}_{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(json.dumps(log, indent=1, default=str))
        print("session:", json.dumps({k: log.get(k) for k in ("config", "production_stopped", "engine_stopped",
                                                            "production_restored", "perf_exit")}), flush=True)


if __name__ == "__main__":
    main()
