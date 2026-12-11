"""Validate agent tasks: the untouched repo must FAIL the hidden suite and the reference fix must PASS
both the visible and hidden suites. usage: python tools/validate_agent_tasks.py [TASK ...]"""
from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V2))


def materialize(root: Path, files: dict):
    for rel, txt in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt)


def pytest(root: Path) -> tuple[bool, str]:
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=root,
                       capture_output=True, text=True, timeout=120, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    return r.returncode == 0, (r.stdout.strip().splitlines() or ["?"])[-1]


def check(name: str) -> bool:
    m = importlib.import_module(f"tasks.agent.{name}")
    ok = True
    with tempfile.TemporaryDirectory() as td:
        for label, overlay, want in (("untouched", {}, False), ("reference", getattr(m, "REFERENCE", None), True)):
            if overlay is None:
                print(f"{name}: no REFERENCE defined (historically validated)")
                continue
            root = Path(td) / label
            materialize(root, {**m.FILES, **overlay})
            vis = pytest(root)
            (root / "tests" / "test_hidden.py").write_text(m.HIDDEN)
            hid = pytest(root)
            print(f"{name:10s} {label:10s} visible={'PASS' if vis[0] else 'FAIL'} ({vis[1]})  hidden={'PASS' if hid[0] else 'FAIL'} ({hid[1]})")
            if hid[0] != want or (want and not vis[0]):
                ok = False
            shutil.rmtree(root)
    return ok


if __name__ == "__main__":
    names = sys.argv[1:] or ["small", "medium", "diagnose", "retrieval"]
    results = {n: check(n) for n in names}
    print("ALL VALID" if all(results.values()) else f"INVALID: {[n for n, v in results.items() if not v]}")
    sys.exit(0 if all(results.values()) else 1)
