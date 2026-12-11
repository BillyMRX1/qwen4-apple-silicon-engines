"""Checkpointed experiment queue. The checkpoint *is* the results directory: a part counts as done only when its
raw file is complete (ends with the memory summary / native-events line, written last). Interrupted partial files
are moved to raw/incomplete/ and the part runs again; completed parts are never repeated.

Plan (in order):
  1. Track B/X core parts per configuration: qualify, decode (sampled), greedy, depth.
  2. Phase 3 on the finalists: quality (public + private core), agent (Pi tasks), longgen, e2e; upstream-conditions
     runs for the same-file Q4 group. Remaining X engines join phase 3 automatically if they qualified and decode
     at >= 150 tok/s median (sampled).
  3. DankAttn pack hash verification against the Hugging Face LFS hashes (no engine needed).
  4. Report tables and charts.

usage: python harness/queue.py status | run
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
V2 = HERE.parent
RES = V2 / "results"
PY = sys.executable

BX = ["tokspur-q4k-direct", "splash-q4k-incoai", "llama-up-q4k-mtp", "llama-up-q4k-nospec",
      "mometal-mlx4-dflash2", "omlx-mlx4-dflash2", "uzu-mirai-m"]
FINALISTS = ["splash-incoai", "llama-up-mtp", "omlx-oq8e-dflash2", "dankattn-prime", "mtplx-oq",
             "tokspur-q4k-speed", "splash-q4k-incoai", "llama-up-q4k-mtp"]
DYNAMIC = ["mometal-mlx4-dflash2", "omlx-mlx4-dflash2", "uzu-mirai-m"]
UPSTREAM = ["tokspur-q4k-speed", "tokspur-q4k-dflash2", "splash-q4k-incoai", "llama-up-q4k-mtp", "splash-incoai"]
P3_PARTS = ["quality", "agent", "longgen", "e2e"]

CMD = {
    "qualify": "{PY} harness/qualify.py {C}",
    "decode": "{PY} harness/perf.py {C} --suite decode --reps 3",
    "greedy": "{PY} harness/perf.py {C} --suite decode --reps 1 --sampling greedy",
    "depth": "{PY} harness/perf.py {C} --suite depth --reps 3 --warm 2",
    "quality": "{PY} harness/quality.py {C} --sets {SETS} --reps 2",
    "agent": "{PY} harness/agent.py {C} --tasks small,medium,diagnose,retrieval --reps 3",
    "longgen": "{PY} harness/perf.py {C} --suite longgen",
    "e2e": "{PY} harness/perf.py {C} --suite e2e --reps 3",
    "upstream": "{PY} harness/upstream.py {C}",
}


def _complete(f: Path) -> bool:
    try:
        lines = f.read_text().splitlines()
        last = json.loads(lines[-1]) if lines else {}
    except Exception:  # noqa: BLE001
        return False
    return bool(last.get("memory") or "native_events" in last or "native_events_error" in last)


def sweep_partials():
    for raw in RES.glob("20*/raw"):
        for f in raw.glob("*.jsonl"):
            if not _complete(f):
                (raw / "incomplete").mkdir(exist_ok=True)
                shutil.move(str(f), raw / "incomplete" / f.name)


def done_parts() -> dict[str, set]:
    done: dict[str, set] = {}
    for day in RES.glob("20*"):
        for q in (day / "qualification").glob("qualify_*.json"):
            c = q.stem[len("qualify_"):]
            done.setdefault(c, set()).add("qualify" if json.loads(q.read_text()).get("qualified") else "qualify-failed")
        for f in (day / "raw").glob("*.jsonl"):
            if not _complete(f):
                continue
            recs = [json.loads(x) for x in f.read_text().splitlines()]
            meta = next((r for r in recs if r.get("meta")), {})
            c = meta.get("config")
            if not c:
                continue
            if f.name.startswith("perf_"):
                suites = {r.get("suite") for r in recs if r.get("suite")}
                samp = meta.get("sampling") or {}
                greedy = samp.get("temperature") == 0.0
                for s in suites:
                    done.setdefault(c, set()).add("greedy" if (s == "decode" and greedy) else s)
            elif f.name.startswith("quality_"):
                done.setdefault(c, set()).add("quality")
            elif f.name.startswith("agent_"):
                done.setdefault(c, set()).add("agent")
            elif f.name.startswith("upstream_"):
                done.setdefault(c, set()).add("upstream")
    if (V2 / "private").exists():  # private core results live outside results/; require them too for `quality`
        priv = {p.name.split("_")[1].rsplit("_", 1)[0] for p in (V2 / "private" / "results").glob("20*/quality_*.jsonl")}
        for c in list(done):
            if "quality" in done[c] and not any(p.startswith(c) for p in priv):
                done[c].discard("quality")
    return done


def median_decode(config: str):
    vals = []
    for f in RES.glob(f"20*/raw/perf_{config}_sampled_*.jsonl"):
        if _complete(f):
            vals += [r["client_decode_tok_s"] for r in map(json.loads, f.read_text().splitlines())
                     if r.get("suite") == "decode" and r.get("client_decode_tok_s") and not r.get("error")]
    vals.sort()
    return vals[len(vals) // 2] if vals else None


def plan() -> list[tuple[str, list[str]]]:
    done = done_parts()
    jobs = []
    for c in BX:
        d = done.get(c, set())
        if "qualify-failed" in d:
            continue
        parts = [p for p in ("qualify", "decode", "greedy", "depth") if p not in d]
        if parts:
            jobs.append((c, parts))
    finalists = list(FINALISTS)
    for c in DYNAMIC:
        m = median_decode(c)
        if "qualify" in done.get(c, set()) and m and m >= 150:
            finalists.append(c)
    for c in finalists:
        parts = [p for p in P3_PARTS if p not in done.get(c, set())]
        if c in UPSTREAM and "upstream" not in done.get(c, set()):
            parts.append("upstream")
        if parts:
            jobs.append((c, parts))
    for c in UPSTREAM:
        if c not in finalists and "upstream" not in done.get(c, set()):
            jobs.append((c, ["upstream"]))
    return jobs


def verify_dankattn_hashes() -> Path:
    """sha256 of every DankAttn Prime pack file vs the Hugging Face LFS sha256 (model identity check)."""
    out = RES / time.strftime("%Y-%m-%d") / "qualification" / "dankattn-prime-hashes.json"
    if out.exists():
        return out
    sys.path.insert(0, str(HERE))
    from common import load_local
    d = Path(os.path.expanduser(load_local()["vars"]["PRIME_DIR"]))
    api = json.load(urllib.request.urlopen("https://huggingface.co/api/models/Dankpaws/Qwen4-35B-A3B-DankAttn-Prime/revision/"
                                           f"{d.name}?blobs=true", timeout=60))
    remote = {s["rfilename"]: (s.get("lfs") or {}).get("sha256") for s in api["siblings"]}
    rows, ok = [], True
    for name, want in sorted(remote.items()):
        p = d / name
        if not p.exists() or not want:
            continue
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 24), b""):
                h.update(chunk)
        match = h.hexdigest() == want
        ok &= match
        rows.append({"file": name, "match": match})
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"repo": "Dankpaws/Qwen4-35B-A3B-DankAttn-Prime", "revision": d.name, "all_match": ok,
                               "files_checked": len(rows), "mismatches": [r["file"] for r in rows if not r["match"]],
                               "checked": time.strftime("%FT%T%z")}, indent=1))
    return out


def run():
    sweep_partials()
    sets = "public,core" if (V2 / "private" / "llb").exists() else "public"
    attempts: dict[str, int] = {}
    while True:
        jobs = plan()
        jobs = [j for j in jobs if attempts.get(j[0] + ",".join(j[1]), 0) < 3]
        if not jobs:
            break
        c, parts = jobs[0]
        key = c + ",".join(parts)
        attempts[key] = attempts.get(key, 0) + 1
        cmds = []
        for p in parts:
            cmds += ["--cmd", CMD[p].format(PY=PY, C="{CONFIG}", SETS=sets)]
        if parts[0] == "qualify" and len(parts) > 1:   # measure only if it qualifies
            chain = " && ".join(CMD[p].format(PY=PY, C="{CONFIG}", SETS=sets) for p in parts)
            cmds = ["--cmd", chain]
        print(f"[{time.strftime('%T')}] RUN {c}: {', '.join(parts)} (attempt {attempts[key]})", flush=True)
        r = subprocess.run([PY, str(HERE / "session.py"), c, *cmds], cwd=V2, stdin=subprocess.DEVNULL)
        sweep_partials()
        if r.returncode != 0:   # preflight busy (another job on the host) or session error: wait, then re-plan
            print(f"[{time.strftime('%T')}] session for {c} returned {r.returncode}; waiting 120 s", flush=True)
            time.sleep(120)
    print(f"[{time.strftime('%T')}] verifying DankAttn hashes ...", flush=True)
    try:
        print("  ->", json.loads(verify_dankattn_hashes().read_text())["all_match"])
    except Exception as e:  # noqa: BLE001
        print("  hash verification failed:", repr(e))
    left = plan()
    print(f"[{time.strftime('%T')}] queue finished; remaining (gave up after 3 attempts): {left}", flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["status"]:
        done = done_parts()
        for c in sorted(done):
            print(f"  done   {c:28s} {', '.join(sorted(done[c]))}")
        for c, parts in plan():
            print(f"  TODO   {c:28s} {', '.join(parts)}")
    elif sys.argv[1:] == ["run"]:
        run()
    else:
        raise SystemExit(__doc__)
