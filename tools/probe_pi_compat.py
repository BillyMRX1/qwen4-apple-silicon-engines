"""Find which part of Pi's chat request an engine rejects (run inside a guarded session: session.py CONFIG --cmd ...).

Sends Pi's captured first request (work/pi-compat/pi_request.json) with one change at a time and prints the HTTP status
of each variant. max_completion_tokens is lowered to 16 so every probe is cheap.
usage: python tools/probe_pi_compat.py CONFIG
"""
import copy
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "harness"))
from common import work_dir  # noqa: E402
from engines import resolve  # noqa: E402


def send(cfg, body):
    body = dict(body, model=cfg["model_id"], stream=False)
    body.pop("stream_options", None) if "stream_options" in body and not body.get("stream") else None
    req = urllib.request.Request(cfg["base"] + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {cfg['key']}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, ""
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(errors="replace")[:200]


def main():
    cfg = resolve(sys.argv[1])
    base = json.loads((work_dir() / "pi-compat" / "pi_request.json").read_text())
    base["max_completion_tokens"] = 16
    variants = {"as sent by Pi (non-streaming)": base}
    for k in ("store", "reasoning_effort", "tools"):
        v = copy.deepcopy(base); v.pop(k, None); variants[f"without {k}"] = v
    v = copy.deepcopy(base); v["max_tokens"] = v.pop("max_completion_tokens"); variants["max_tokens instead of max_completion_tokens"] = v
    for t in base.get("tools", []):
        v = copy.deepcopy(base); v["tools"] = [t]; variants[f"only tool {t['function']['name']}"] = v
    out = {}
    for name, body in variants.items():
        code, err = send(cfg, body)
        out[name] = {"status": code, "error": err}
        print(f"{code}  {name}  {err[:120]}", flush=True)
    bad = [t for t in base.get("tools", []) if out[f"only tool {t['function']['name']}"]["status"] != 200]
    for t in bad:   # which schema keywords does the engine refuse?
        props = t["function"]["parameters"].get("properties", {})
        for pname in props:
            v = copy.deepcopy(base); tt = copy.deepcopy(t)
            tt["function"]["parameters"]["properties"].pop(pname)
            req = tt["function"]["parameters"].get("required")
            if req and pname in req:
                tt["function"]["parameters"]["required"] = [r for r in req if r != pname]
            v["tools"] = [tt]
            code, err = send(cfg, v)
            print(f"{code}  tool {t['function']['name']} without property {pname}: {json.dumps(props[pname])[:160]}", flush=True)
    (work_dir() / "pi-compat" / f"probe_{cfg['name']}.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
