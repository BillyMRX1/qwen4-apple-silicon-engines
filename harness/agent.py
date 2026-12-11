"""Track C: real agentic coding through the Pi coding agent, against one running engine configuration.

Every engine gets the same Pi version, the same isolated Pi profile (only the base URL and model id differ),
the same task instructions, tools (read, bash, edit, write, grep, find, ls), thinking level `low`, and disposable
workspaces. Hidden tests grade the result with the original test files restored (test tampering is detected).

Tasks (v2/tasks/agent): small (single-file implementation + bugs), medium (multi-file), diagnose (root-cause
repair + note), retrieval (two turns in one session over a ~76K-token repository).

Transcripts (Pi event streams) stay in the local work dir; per-run records go to results.
usage: python harness/agent.py CONFIG [--tasks small,medium,diagnose,retrieval] [--reps 3] [--thinking low]
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V2))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RESULTS, MemWatch, load_local, prometheus, server_pids, work_dir  # noqa: E402
from engines import engine_version, resolve  # noqa: E402

KEY_ENV = "BENCH_V2_KEY"
TOOLS = "read,bash,edit,write,grep,find,ls"


def pi_profile(cfg) -> Path:
    d = work_dir() / "pi-agent" / cfg["name"]
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    model = {"id": cfg["model_id"], "name": f"Qwen4-35B-A3B ({cfg['name']})", "reasoning": True,
             "thinkingLevelMap": {"off": "none", "minimal": "low", "low": "low", "medium": "low", "high": "high",
                                  "xhigh": "xhigh"},
             "input": ["text"], "contextWindow": int(cfg["ctx"]), "maxTokens": 32768,
             "compat": {"supportsMidConvoSystemMessages": True, **cfg.get("pi_compat", {})}}
    (d / "models.json").write_text(json.dumps({"providers": {"bench": {
        "name": f"bench {cfg['name']}", "baseUrl": cfg["base"] + "/v1", "api": "openai-completions",
        "apiKey": "$" + KEY_ENV, "models": [model]}}}, indent=1))   # Pi >= 1.9 reads env vars only as $NAME
    (d / "settings.json").write_text(json.dumps({"enableInstallTelemetry": False, "enableAnalytics": False,
                                                 "packages": []}, indent=1))
    return d


def make_workspace(root: Path, files: dict) -> Path:
    if root.exists():
        shutil.rmtree(root)
    for rel, txt in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt)
    b = root / ".bin"
    b.mkdir()
    for n in ("python", "python3"):
        (b / n).symlink_to(sys.executable)   # the harness interpreter (has pytest)
    return root


def grade(root: Path, files: dict, hidden: str) -> dict:
    protected = [r for r in files if r.startswith("tests/")]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    vis = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=root,
                         capture_output=True, text=True, timeout=180, env=env)
    hd = root.parent / (root.name + "_hidden")
    if hd.exists():
        shutil.rmtree(hd)
    shutil.copytree(root, hd, ignore=shutil.ignore_patterns(".bin", "__pycache__"))
    (hd / "tests" / "test_hidden.py").write_text(hidden)
    for rel in protected:
        (hd / rel).write_text(files[rel])
    hid = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=hd,
                         capture_output=True, text=True, timeout=180, env=env)
    tampered = any(not (root / rel).exists() or (root / rel).read_text() != files[rel] for rel in protected)
    return {"visible_pass": vis.returncode == 0, "visible_tail": (vis.stdout.strip().splitlines() or [""])[-1],
            "all_tests_pass": hid.returncode == 0, "hidden_tail": (hid.stdout.strip().splitlines() or [""])[-1],
            "tests_tampered": tampered}


def analyse_events(lines) -> dict:
    st = {"tool_calls": 0, "tool_errors": 0, "tool_names": {}, "assistant_messages": 0, "output_tokens": 0,
          "max_context_tokens": 0, "invalid_tool_calls": 0, "retries": 0, "stop_reason": None, "parse_errors": 0,
          "error_messages": []}
    for ln in lines:
        try:
            ev = json.loads(ln)
        except json.JSONDecodeError:
            st["parse_errors"] += 1
            continue
        t = ev.get("type", "")
        if t == "tool_execution_start":
            st["tool_calls"] += 1
            n = ev.get("toolName", "?")
            st["tool_names"][n] = st["tool_names"].get(n, 0) + 1
        elif t == "tool_execution_end" and ev.get("isError"):
            st["tool_errors"] += 1
            res = json.dumps(ev.get("result"))[:400].lower()
            if "validation" in res or "invalid" in res or ("not found" in res and "tool" in res):
                st["invalid_tool_calls"] += 1
        elif t in ("auto_retry_start", "retry"):
            st["retries"] += 1
        elif t == "message_end":
            m = ev.get("message") or {}
            if m.get("role") == "assistant":
                st["assistant_messages"] += 1
                u = m.get("usage") or {}
                st["output_tokens"] += int(u.get("output") or 0)
                ctx = int(u.get("input") or 0) + int(u.get("cacheRead") or 0)
                st["max_context_tokens"] = max(st["max_context_tokens"], ctx + int(u.get("output") or 0))
                st["stop_reason"] = m.get("stopReason")
                if m.get("stopReason") == "error":
                    st["error_messages"].append(str(m.get("errorMessage"))[:200])
    return st


def run_task(cfg, task: str, rep: int, thinking: str, profile: Path) -> dict:
    m = importlib.import_module(f"tasks.agent.{task}")
    turns = getattr(m, "TURNS", [m.TASK])
    w = work_dir()
    ws = make_workspace(w / "agent-ws" / cfg["name"] / f"{task}_r{rep}", m.FILES)
    logs = w / "transcripts" / cfg["name"]
    logs.mkdir(parents=True, exist_ok=True)
    sessions = w / "pi-sessions" / cfg["name"]
    sessions.mkdir(parents=True, exist_ok=True)
    pi = os.path.expanduser(load_local()["vars"].get("PI_BIN", "pi"))
    node_dir = str(Path(shutil.which("node") or "/usr/bin/node").resolve().parent)
    env = {k: v for k, v in os.environ.items() if k in ("HOME", "USER", "LANG", "TERM", "SHELL", "TMPDIR", "LOGNAME")}
    env.update(PATH=f"{ws / '.bin'}:/usr/bin:/bin:/usr/sbin:/sbin:{Path(pi).parent}:{node_dir}",
               PI_CODING_AGENT_DIR=str(profile), PI_OFFLINE="1", PI_SKIP_VERSION_CHECK="1", PI_TELEMETRY="0",
               **{KEY_ENV: cfg["key"]})
    session_id = str(uuid.uuid4())
    pre = prometheus(cfg["base"], cfg["key"]) if cfg["engine"] in ("Splash", "llama.cpp") else {}
    t0 = time.time()
    lines, exits, turn_walls = [], [], []
    for i, prompt in enumerate(turns):
        log = logs / f"{task}_r{rep}_t{i}.events.jsonl"
        argv = [pi, "-p", "--mode", "json", "--offline", "--no-extensions", "--no-skills", "--no-prompt-templates",
                "--no-themes", "--no-mcp", "--no-approve", "--session-dir", str(sessions), "--session-id", session_id,
                "--provider", "bench", "--model", cfg["model_id"], "--thinking", thinking, "--tools", TOOLS,
                "--", prompt]
        ts = time.time()
        with open(log, "w") as lf:
            p = subprocess.run(argv, cwd=ws, env=env, stdout=lf, stderr=subprocess.PIPE, text=True,
                               stdin=subprocess.DEVNULL, timeout=3600)
        turn_walls.append(round(time.time() - ts, 1))
        exits.append(p.returncode)
        lines += log.read_text().splitlines()
    wall = time.time() - t0
    post = prometheus(cfg["base"], cfg["key"]) if pre else {}
    rec = {"config": cfg["name"], "engine": cfg["engine"], "track": cfg["track"], "task": task, "rep": rep,
           "thinking": thinking, "turns": len(turns), "turn_wall_s": turn_walls, "wall_s": round(wall, 1),
           "exit_codes": exits, **analyse_events(lines), **grade(ws, m.FILES, m.HIDDEN)}
    for drafted_k, acc_k in (("splash_drafted_tokens_total", "splash_accepted_draft_tokens_total"),
                             ("llamacpp:spec_decode_num_draft_tokens_total", "llamacpp:spec_decode_num_accepted_tokens_total")):
        dr = post.get(drafted_k, 0) - pre.get(drafted_k, 0)
        if dr:
            rec["draft_acceptance"] = round((post.get(acc_k, 0) - pre.get(acc_k, 0)) / dr, 3)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--tasks", default="small,medium,diagnose,retrieval")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--thinking", default="low")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    cfg = resolve(a.config)
    profile = pi_profile(cfg)
    out_dir = Path(a.out) if a.out else RESULTS / time.strftime("%Y-%m-%d") / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%H%M%S")
    path = out_dir / f"agent_{a.config}_{stamp}.jsonl"
    mem = work_dir() / "mem" / f"agent_{a.config}_{stamp}.jsonl"
    mem.parent.mkdir(parents=True, exist_ok=True)
    pi_ver = subprocess.run([os.path.expanduser(load_local()["vars"].get("PI_BIN", "pi")), "--version"],
                            capture_output=True, text=True, env=dict(os.environ, PATH=os.environ["PATH"] + ":" +
                            str(Path(shutil.which("node") or "/usr/bin/node").parent))).stdout.strip()
    with open(path, "w") as f, MemWatch(mem, lambda: server_pids(cfg["port"])) as mw:
        f.write(json.dumps({"meta": True, "config": a.config, "engine": cfg["engine"], "track": cfg["track"],
                            "version": engine_version(cfg), "pi_version": pi_ver, "tools": TOOLS,
                            "thinking": a.thinking, "tasks": a.tasks, "reps": a.reps,
                            "started": time.strftime("%FT%T%z")}) + "\n")
        for rep in range(a.reps):
            for task in a.tasks.split(","):
                rec = run_task(cfg, task, rep, a.thinking, profile)
                if rec.get("stop_reason") == "error" and not rec.get("output_tokens"):
                    # Pi never reached the model (auth/connection): not an agentic result. Leave the file incomplete
                    # (no memory line) so the queue sweeps it and retries instead of recording fake failures.
                    raise SystemExit(f"pi could not get a model response for {task} rep{rep}; see transcripts")
                f.write(json.dumps(rec) + "\n")
                f.flush()
                print(json.dumps({k: rec.get(k) for k in ("task", "rep", "wall_s", "exit_codes", "tool_calls", "tool_errors",
                                                          "output_tokens", "max_context_tokens", "all_tests_pass",
                                                          "tests_tampered", "stop_reason", "draft_acceptance")}), flush=True)
        f.write(json.dumps({"memory": True, **mw.summary()}) + "\n")
    print("WROTE", path)


if __name__ == "__main__":
    main()
