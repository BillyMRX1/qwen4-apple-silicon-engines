"""Minimal qualification of a running engine before any long measurement (about a minute).

Checks: /v1/models lists a model; auth is enforced (when a key is configured); plain chat; streaming deltas;
reasoning on vs off (`reasoning_effort`); a single tool call with valid JSON arguments; a tool-result round trip;
Indonesian and Japanese prompts. Writes one JSON record; exit 0 only if the core checks pass.
usage: python harness/qualify.py CONFIG [--out DIR]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RESULTS, _req, get_json, stream_chat  # noqa: E402
from engines import engine_version, resolve  # noqa: E402

TOOL = [{"type": "function", "function": {"name": "read_file", "description": "Read a file",
         "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}}]


def chat(cfg, msgs, **kw):
    body = {"model": cfg["model_id"], "messages": msgs, "max_tokens": kw.pop("max_tokens", 1500),
            "temperature": 0.7, "top_p": 0.95, "top_k": 20, **kw}
    return stream_chat(cfg["base"], body, cfg["key"], timeout=600)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    cfg = resolve(a.config)
    res = {"config": a.config, "engine": cfg["engine"], "version": engine_version(cfg), "checks": {}}
    c = res["checks"]
    try:
        models = get_json(cfg["base"] + "/v1/models", cfg["key"])
        ids = [m.get("id") for m in models.get("data", [])]
        c["models"] = {"ok": bool(ids), "ids": ids[:5]}
        if cfg["model_id"] == "auto" and ids:
            cfg["model_id"] = ids[0]
    except Exception as e:  # noqa: BLE001
        c["models"] = {"ok": False, "error": repr(e)[:200]}
    try:
        _req(cfg["base"] + "/v1/models", key=None, timeout=10).close()
        c["auth_enforced"] = {"ok": False, "detail": "no-key request accepted"}
    except urllib.error.HTTPError as e:
        c["auth_enforced"] = {"ok": e.code in (401, 403), "status": e.code}
    except Exception as e:  # noqa: BLE001
        c["auth_enforced"] = {"ok": False, "error": repr(e)[:120]}
    q = [{"role": "user", "content": "What is 17*23? Reply with the number only."}]
    for name, extra in (("chat_no_think", {"reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}),
                        ("chat_think_low", {"reasoning_effort": "low"})):
        r = chat(cfg, q, **extra)
        c[name] = {"ok": "391" in r["content"] and not r["error"], "content": r["content"].strip()[:60],
                   "reasoning_chars": len(r["reasoning"]), "deltas": r["n_deltas"], "ttft_s": r["t_first"],
                   "error": r["error"]}
    c["streaming"] = {"ok": c["chat_think_low"]["deltas"] > 1}
    c["reasoning_switch"] = {"ok": c["chat_think_low"]["reasoning_chars"] > 0 and c["chat_no_think"]["reasoning_chars"] == 0,
                             "note": "reasoning chars low vs none"}
    r = chat(cfg, [{"role": "user", "content": "What port does config/app.yaml set? Use the tool."}], tools=TOOL,
             reasoning_effort="low")
    tc = r["tool_calls"]
    args_ok = False
    try:
        args_ok = bool(tc) and json.loads(tc[0]["function"]["arguments"]).get("path", "").endswith("app.yaml")
    except Exception:  # noqa: BLE001
        pass
    c["tool_call"] = {"ok": bool(args_ok and tc and tc[0]["function"]["name"] == "read_file"), "calls": list(tc)[:2], "error": r["error"]}
    if args_ok:
        call = {"id": tc[0].get("id") or "call_1", "type": "function", "function": tc[0]["function"]}
        r2 = chat(cfg, [{"role": "user", "content": "What port does config/app.yaml set? Use the tool."},
                        {"role": "assistant", "content": "", "tool_calls": [call]},
                        {"role": "tool", "tool_call_id": call["id"], "content": "server:\n  port: 8443\n"}],
                  tools=TOOL, reasoning_effort="low")
        c["tool_roundtrip"] = {"ok": "8443" in r2["content"], "content": r2["content"].strip()[:80], "error": r2["error"]}
    for name, prompt, want in (("indonesian", "Jawab dalam Bahasa Indonesia: berapa 128 dikurangi 16? Sebutkan angkanya.", "112"),
                               ("japanese", "日本語で答えてください：128から16を引くといくつですか。", "112")):
        r = chat(cfg, [{"role": "user", "content": prompt}], reasoning_effort="low")
        c[name] = {"ok": want in r["content"], "content": r["content"].strip()[:80], "error": r["error"]}
    core = ["models", "chat_no_think", "chat_think_low", "streaming", "tool_call", "tool_roundtrip"]
    res["qualified"] = all(c.get(k, {}).get("ok") for k in core)
    res["time"] = time.strftime("%FT%T%z")
    out_dir = Path(a.out) if a.out else RESULTS / time.strftime("%Y-%m-%d") / "qualification"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"qualify_{a.config}.json").write_text(json.dumps(res, indent=1, default=str))
    for k, v in c.items():
        print(f"  {k:18s} {'OK ' if v.get('ok') else 'NO '} {json.dumps({x: y for x, y in v.items() if x != 'ok'}, default=str)[:150]}")
    print("QUALIFIED" if res["qualified"] else "NOT QUALIFIED")
    sys.exit(0 if res["qualified"] else 1)


if __name__ == "__main__":
    main()
