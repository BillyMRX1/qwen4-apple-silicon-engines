"""'Upstream conditions' workloads, modelled on Tokspur's published method (tokspur.com/results, 2026-12-09/10):

  short  : six prompts, fresh conversation state each, greedy, ~48 output tokens each (Tokspur's native run used
           6 prompts with 278 token intervals in total, ~46 tokens per prompt; its prompts are not published, so ours
           are listed below). Reported: client decode / e2e, plus the engine's own native timer when its log has one.
  cached : one ~2,059-token Rust prompt sent once to warm the prefix cache, then 3 timed requests for 256 tokens,
           temperature 0; e2e tok/s = completion tokens / whole HTTP request (Tokspur: 344.0 tok/s, 0.74 s, 74 ms
           to the first payload, mean of 2 runs).
These are reported separately from the standard V2 suites and never mixed with them.
usage: python harness/upstream.py CONFIG [--out DIR]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RESULTS, stream_chat  # noqa: E402
from engines import engine_version, resolve  # noqa: E402
from perf import tokenizer  # noqa: E402

SHORT = [
    "Write a Python function that returns the n-th Fibonacci number iteratively.",
    "In Rust, write a function that reverses the words in a string slice and returns a String.",
    "Explain in two sentences what a mutex is.",
    "Write a SQL query that returns the ten most recent orders with their customer names.",
    "Write a JavaScript function that debounces another function.",
    "Write a C# method that checks whether a string is a palindrome, ignoring case.",
]


def rust_module(target_tokens: int, tok) -> str:
    body, i = [], 0
    while True:
        i += 1
        body.append(
            f"/// Accumulates samples for metric #{i} and reports windowed statistics.\n"
            f"pub struct Window{i} {{\n    samples: Vec<f64>,\n    cap: usize,\n}}\n\n"
            f"impl Window{i} {{\n    pub fn new(cap: usize) -> Self {{ Self {{ samples: Vec::with_capacity(cap), cap }} }}\n"
            f"    pub fn push(&mut self, v: f64) {{\n        if self.samples.len() == self.cap {{ self.samples.remove(0); }}\n"
            f"        self.samples.push(v);\n    }}\n"
            f"    pub fn mean(&self) -> Option<f64> {{\n        if self.samples.is_empty() {{ return None; }}\n"
            f"        Some(self.samples.iter().sum::<f64>() / self.samples.len() as f64)\n    }}\n}}\n\n")
        text = "// metrics.rs\n" + "".join(body)
        if len(tok.encode(text, add_special_tokens=False).ids) >= target_tokens - 60:
            return text


def native_from_log(cfg, since: float) -> list[dict]:
    """Engine-internal timing events written to the server log after `since` (Tokspur --telemetry-stdout)."""
    out = []
    try:
        for line in Path(cfg["log"]).read_text(errors="replace").splitlines():
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("event") in ("request_timing", "done") and float(ev.get("ts", ev.get("time", since + 1)) or 0) >= since:
                out.append(ev)
    except FileNotFoundError:
        pass
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    cfg = resolve(a.config)
    tok = tokenizer()
    out_dir = Path(a.out) if a.out else RESULTS / time.strftime("%Y-%m-%d") / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"upstream_{a.config}_{time.strftime('%H%M%S')}.jsonl"
    t_start = time.time()
    log_offset = Path(cfg["log"]).stat().st_size if Path(cfg["log"]).exists() else 0
    with open(path, "w") as f:
        f.write(json.dumps({"meta": True, "config": a.config, "engine": cfg["engine"], "track": cfg["track"],
                            "version": engine_version(cfg), "started": time.strftime("%FT%T%z")}) + "\n")
        for i, p in enumerate(SHORT):
            body = {"model": cfg["model_id"], "max_tokens": 48, "temperature": 0.0, "top_k": 1,
                    "reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False},
                    "messages": [{"role": "system", "content": f"[fresh {time.time_ns()}]"}, {"role": "user", "content": p}]}
            r = stream_chat(cfg["base"], body, cfg["key"])
            ct = (r["usage"] or {}).get("completion_tokens")
            rec = {"test": "short", "i": i, "completion_tokens": ct, "ttft_s": r["t_first"], "t_total_s": r["t_total"],
                   "client_decode_tok_s": round((ct - 1) / (r["t_last"] - r["t_first"]), 2) if ct and ct > 1 and r["t_last"] and r["t_last"] > r["t_first"] else None,
                   "client_e2e_tok_s": round(ct / r["t_total"], 2) if ct else None, "error": r["error"]}
            f.write(json.dumps(rec) + "\n")
            print(f"  short {i} ct={ct} dec={rec['client_decode_tok_s']} e2e={rec['client_e2e_tok_s']} err={r['error']}", flush=True)
        prompt = rust_module(2059, tok) + "\n\nAdd a `variance(&self) -> Option<f64>` method to Window1 and explain it. Write only Rust code."
        body = {"model": cfg["model_id"], "max_tokens": 256, "temperature": 0.0, "top_k": 1, "reasoning_effort": "none",
                "chat_template_kwargs": {"enable_thinking": False},
                "messages": [{"role": "user", "content": prompt}]}
        warm = stream_chat(cfg["base"], body, cfg["key"])
        f.write(json.dumps({"test": "cached_warmup", "prompt_tokens": (warm["usage"] or {}).get("prompt_tokens"),
                            "ttft_s": warm["t_first"], "error": warm["error"]}) + "\n")
        for rep in range(3):
            r = stream_chat(cfg["base"], body, cfg["key"])
            u = r["usage"] or {}
            ct = u.get("completion_tokens")
            rec = {"test": "cached", "rep": rep, "prompt_tokens": u.get("prompt_tokens"),
                   "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"), "completion_tokens": ct,
                   "ttft_s": r["t_first"], "t_total_s": r["t_total"],
                   "client_e2e_tok_s": round(ct / r["t_total"], 2) if ct else None,
                   "client_decode_tok_s": round((ct - 1) / (r["t_last"] - r["t_first"]), 2) if ct and ct > 1 and r["t_last"] and r["t_last"] > r["t_first"] else None,
                   "error": r["error"]}
            f.write(json.dumps(rec) + "\n")
            print(f"  cached rep{rep} pt={rec['prompt_tokens']} cached={rec['cached_tokens']} ct={ct} total={round(r['t_total'], 3)}s "
                  f"e2e={rec['client_e2e_tok_s']} ttft={r['t_first'] and round(r['t_first'], 3)}", flush=True)
        # engine-native telemetry (Tokspur): keep the raw events emitted during this run
        try:
            with open(cfg["log"], "rb") as lf:
                lf.seek(log_offset)
                raw = lf.read().decode(errors="replace").splitlines()
            native = [json.loads(x) for x in raw if x.startswith("{") and '"event"' in x]
            f.write(json.dumps({"native_events": native[-200:]}) + "\n")
        except Exception as e:  # noqa: BLE001
            f.write(json.dumps({"native_events_error": repr(e)}) + "\n")
    print("WROTE", path, f"({round(time.time() - t_start)} s)")


if __name__ == "__main__":
    main()
