"""V2 performance workloads against one running engine configuration (OpenAI-compatible HTTP).

Suites
  decode : one ~1K-token prompt per content category, 512 output tokens, thinking off.
           Speculative decoding speed depends on how predictable the text is, so categories are reported separately.
  depth  : the same coding request on real source code at 1K/4K/16K/32K/64K/128K prompt tokens, thinking off,
           cold (unique prefix, nothing cached) and warm (identical prompt resent: prefix-cache hit).

Every record keeps three kinds of rate apart (they are never interchangeable):
  client_*  measured by this client from the SSE stream (TTFT, decode from first to last delta, end-to-end)
  server_*  reported by the engine itself (llama.cpp `timings`, Splash/llama Prometheus deltas), when available
Native kernel throughput (engine-internal timers with no HTTP) is not measured here; engines' own bench tools
are recorded separately and labelled as such.

usage: python harness/perf.py CONFIG [--suite decode,depth] [--reps 3] [--sampling sampled|greedy]
       [--depths 1024,4096,...] [--out results/<date>/raw]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RESULTS, MemWatch, load_local, prometheus, server_pids, stream_chat, work_dir  # noqa: E402
from engines import engine_version, resolve  # noqa: E402

SAMPLING = {
    "sampled": {"temperature": 1.0, "top_p": 0.95, "top_k": 20},  # same as the historical 2026-12-11 runs
    "greedy": {"temperature": 0.0, "top_k": 1},
}
NO_THINK = {"reasoning_effort": "none", "chat_template_kwargs": {"enable_thinking": False}}

PREAMBLE = (
    "You are a senior engineer working in a large production repository. Follow the instructions exactly. "
    "Write complete, working output with no placeholders and no commentary outside what is asked for.\n\n"
    "Project conventions:\n"
    + "".join(f"- Rule {i}: keep functions small, name things for what they do, handle errors explicitly, "
              f"log at boundaries, and test every public behaviour (area {i}).\n" for i in range(1, 25))
)

CATEGORIES = {
    "prose": "Write a detailed technical article (at least 600 words) explaining how a write-ahead log makes a "
             "database crash-safe, covering fsync ordering, checkpoints, torn pages and recovery.",
    "python": "Write a complete Python 3.12 module implementing an asyncio-based rate-limited HTTP fetcher with a "
              "token bucket, retries with jittered exponential backoff, per-host concurrency limits, structured "
              "logging, type hints and docstrings, followed by pytest tests.",
    "csharp": "Write a complete C# (.NET 9) Unity-style inventory system: an `Inventory` class with stackable "
              "items, weight limits, events for add/remove/change, JSON save/load with System.Text.Json, and "
              "NUnit tests.",
    "rust": "Write a complete Rust 2024 crate `lru_ttl` implementing a thread-safe LRU cache with per-entry TTL "
            "using `parking_lot`, with doc comments, a builder, and unit tests.",
    "json": "Produce a JSON array of 25 realistic customer orders. Each order has id, customer {id, name, email, "
            "country}, items [{sku, name, qty, unit_price}], currency, status, created_at (ISO 8601) and "
            "shipping {method, cost, address}. Output only the JSON.",
    "reasoning": "Solve step by step, showing all work: a warehouse has 7 conveyor belts with different speeds "
                 "and failure probabilities (invent precise numbers and state them). Compute expected daily "
                 "throughput, the best maintenance schedule under a 3-belt-per-day limit, and justify it.",
    "toolcall": "Plan the migration of a 12-service system from VM hosts to containers. For each service, call "
                "the `create_ticket` tool once with a precise title, estimate, dependencies and acceptance "
                "criteria. Call the tool for all 12 services.",
}
TOOLS = [{"type": "function", "function": {
    "name": "create_ticket", "description": "Create a migration ticket",
    "parameters": {"type": "object", "required": ["title", "estimate_days", "depends_on", "acceptance"],
                   "properties": {"title": {"type": "string"}, "estimate_days": {"type": "number"},
                                  "depends_on": {"type": "array", "items": {"type": "string"}},
                                  "acceptance": {"type": "array", "items": {"type": "string"}}}}}}]

DEPTH_TASK = ("\n\n---\nTASK: Using the code above as reference only, write a self-contained Python 3 module "
              "implementing a thread-safe bounded LRU cache with per-entry TTL and a get_or_compute(key, fn) "
              "helper that prevents duplicate concurrent computation. Output only the code.")


def _loop_suspect(text: str) -> bool:
    """Degenerate repetition: one non-trivial line 5+ times, or one 12-word window 4+ times."""
    from collections import Counter
    lines = [x.strip() for x in text.splitlines() if len(x.strip()) > 20]
    if lines and Counter(lines).most_common(1)[0][1] >= 5:
        return True
    w = text.split()
    g = Counter(" ".join(w[i:i + 12]) for i in range(0, max(0, len(w) - 12)))
    return bool(g) and g.most_common(1)[0][1] >= 4


def tokenizer():
    try:
        from tokenizers import Tokenizer
    except ImportError:
        return None
    p = load_local().get("vars", {}).get("TOKENIZER_JSON")
    return Tokenizer.from_file(os.path.expanduser(p)) if p else None


def corpus(n_tokens: int, tok, salt: str) -> str:
    """Real, public source code (llama.cpp at the pinned clone) trimmed to n_tokens by the Qwen4 tokenizer."""
    root = Path(os.path.expanduser(load_local()["vars"].get("CORPUS_DIR", "")))
    files = sorted(p for d in ("src", "common", "tools/server", "ggml/src") for p in (root / d).rglob("*")
                   if p.suffix in (".cpp", ".h", ".c") and p.is_file())
    parts, total = [f"[{salt}]\n"], 0
    for p in files:
        chunk = f"\n// ==== FILE: {p.relative_to(root)} ====\n" + p.read_text(errors="replace")
        ids = tok.encode(chunk, add_special_tokens=False).ids
        if total + len(ids) >= n_tokens:
            parts.append(tok.decode(ids[: n_tokens - total]))
            break
        parts.append(chunk)
        total += len(ids)
    return "".join(parts)


def server_snapshot(cfg):
    if cfg["engine"] in ("Splash", "llama.cpp"):
        return prometheus(cfg["base"], cfg["key"])
    return {}


def delta(a: dict, b: dict) -> dict:
    return {k: round(b[k] - a.get(k, 0), 4) for k in b if isinstance(b[k], (int, float)) and b[k] != a.get(k, 0)}


def run_one(cfg, out, *, suite, label, messages, max_tokens, sampling, seed, extra=None, rep=0, cache_state=None,
            ctx_target=None, tok=None):
    body = {"model": cfg["model_id"], "messages": messages, "max_tokens": max_tokens, "seed": seed,
            **SAMPLING[sampling], **NO_THINK, **(extra or {})}
    pre = server_snapshot(cfg)
    r = stream_chat(cfg["base"], body, cfg["key"])
    post = server_snapshot(cfg)
    u = r.get("usage") or {}
    pt, ct = u.get("prompt_tokens"), u.get("completion_tokens")
    cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens")
    text = r["reasoning"] + r["content"] + "".join(t["function"]["arguments"] for t in r["tool_calls"])
    rec = {"config": cfg["name"], "engine": cfg["engine"], "track": cfg["track"], "suite": suite, "label": label,
           "rep": rep, "sampling": sampling, "seed": seed, "cache_state": cache_state, "ctx_target": ctx_target,
           "prompt_tokens": pt, "completion_tokens": ct, "cached_tokens": cached,
           "local_completion_tokens": len(tok.encode(text, add_special_tokens=False).ids) if tok and text else None,
           "finish_reason": r["finish_reason"], "error": r["error"], "n_deltas": r["n_deltas"],
           "reasoning_chars": len(r["reasoning"]), "content_chars": len(r["content"]), "tool_calls": len(r["tool_calls"]),
           "client_ttft_s": r["t_first"], "client_total_s": r["t_total"], "max_tokens": max_tokens,
           "loop_suspect": _loop_suspect(text),
           # stopped well before the cap on a workload written to produce long output (tool calls may end early)
           "early_eos": bool(r["finish_reason"] == "stop" and ct is not None and ct < 0.9 * max_tokens
                             and suite in ("decode", "depth", "longgen", "e2e") and label != "toolcall"),
           "incomplete": bool(r["error"] or r["finish_reason"] not in ("stop", "length", "tool_calls"))}
    if r["t_first"] and r["t_last"] and ct and ct > 1 and r["t_last"] > r["t_first"]:
        rec["client_decode_tok_s"] = round((ct - 1) / (r["t_last"] - r["t_first"]), 2)
    if ct and r["t_total"]:
        rec["client_e2e_tok_s"] = round(ct / r["t_total"], 2)
    if r["t_first"] and pt:
        rec["client_prefill_tok_s"] = round((pt - (cached or 0)) / r["t_first"], 1)
    if r["timings"]:
        t = r["timings"]
        rec["server_timings"] = t
        rec["server_decode_tok_s"] = t.get("predicted_per_second")
        rec["server_prefill_tok_s"] = t.get("prompt_per_second")
        if t.get("draft_n"):
            rec["server_draft_n"], rec["server_draft_accepted"] = t.get("draft_n"), t.get("draft_n_accepted")
    if r["server_extra"]:
        rec["server_extra"] = r["server_extra"]
    if sampling == "greedy":  # kept for exactness checks (same weights + greedy => text should match across engines)
        import hashlib
        rec["text_sha256"] = hashlib.sha256(text.encode()).hexdigest()
        rec["text"] = text[:6000]
    d = delta(pre, post)
    if d:
        rec["server_counters_delta"] = d
    drafted = next((v for k, v in d.items() if k.startswith("splash_drafted_tokens_total")), None)
    accepted = next((v for k, v in d.items() if k.startswith("splash_accepted_draft_tokens_total")), None)
    if drafted:
        rec["server_draft_n"], rec["server_draft_accepted"] = drafted, accepted
    if rec.get("server_draft_n"):
        rec["acceptance"] = round(rec["server_draft_accepted"] / rec["server_draft_n"], 3)
    out.write(json.dumps(rec) + "\n")
    out.flush()
    return rec


def suite_decode(cfg, out, reps, sampling, tok):
    for rep in range(reps):
        for cat, task in CATEGORIES.items():
            msgs = [{"role": "system", "content": PREAMBLE}, {"role": "user", "content": task}]
            extra = {"tools": TOOLS} if cat == "toolcall" else None
            r = run_one(cfg, out, suite="decode", label=cat, messages=msgs, max_tokens=512, sampling=sampling,
                        seed=1000 + rep, extra=extra, rep=rep, tok=tok)
            print(f"  decode {cat:9s} rep{rep} ct={r['completion_tokens']} dec={r.get('client_decode_tok_s')} "
                  f"acc={r.get('acceptance')} err={r['error']}", flush=True)


DEPTH_TTFT_LIMIT = 600.0   # s: a depth whose projected cold TTFT exceeds this is skipped (and all deeper ones)
DEPTH_SLOW_TTFT = 180.0    # s: above this, a depth gets one cold request and no warm repeats


def suite_depth(cfg, out, reps, sampling, tok, depths, warm):
    """Bounded runtime: very slow prefill (e.g. ~40 tok/s) would make 64K-125K take hours per request. Each skip or
    rep reduction is written as its own record (error starts with 'skipped') so it is reported, never silent."""
    last = None   # (ctx, cold ttft) of the previous depth
    for ctx in depths:
        if last and last[1]:
            projected = last[1] * ctx / last[0]
            if projected > DEPTH_TTFT_LIMIT:
                for c in [d for d in depths if d >= ctx]:
                    out.write(json.dumps({"config": cfg["name"], "engine": cfg["engine"], "track": cfg["track"],
                                          "suite": "depth", "label": "code", "ctx_target": c, "cache_state": "cold",
                                          "sampling": sampling, "error": f"skipped (time budget): projected cold TTFT "
                                          f"{last[1] * c / last[0]:.0f} s > {DEPTH_TTFT_LIMIT:.0f} s, from "
                                          f"{last[1]:.0f} s at {last[0]}"}) + "\n")
                    print(f"  depth {c:>6} SKIPPED (projected cold TTFT {last[1] * c / last[0]:.0f} s)", flush=True)
                out.flush()
                return
        n_reps, n_warm = reps, warm
        for rep in range(reps):
            if rep >= n_reps:
                break
            salt = f"cold {time.time_ns()} {rep}"
            msgs = [{"role": "system", "content": "You are a senior software engineer."},
                    {"role": "user", "content": corpus(ctx, tok, salt) + DEPTH_TASK}]
            r = run_one(cfg, out, suite="depth", label="code", messages=msgs, max_tokens=512, sampling=sampling,
                        seed=2000 + rep, rep=rep, cache_state="cold", ctx_target=ctx, tok=tok)
            print(f"  depth {ctx:>6} cold rep{rep} pt={r['prompt_tokens']} ttft={r['client_ttft_s'] and round(r['client_ttft_s'], 2)} "
                  f"dec={r.get('client_decode_tok_s')} err={r['error']}", flush=True)
            if rep == 0:
                last = (ctx, r.get("client_ttft_s"))
                if r.get("client_ttft_s") and r["client_ttft_s"] > DEPTH_SLOW_TTFT:
                    n_reps, n_warm = 1, 0
                    out.write(json.dumps({"config": cfg["name"], "engine": cfg["engine"], "track": cfg["track"],
                                          "suite": "depth", "label": "code", "ctx_target": ctx, "cache_state": "cold",
                                          "sampling": sampling, "error": f"skipped (time budget): reps 2-{reps} and warm "
                                          f"repeats, cold TTFT {r['client_ttft_s']:.0f} s > {DEPTH_SLOW_TTFT:.0f} s"}) + "\n")
                    print(f"  depth {ctx:>6} reduced to n=1 (cold TTFT {r['client_ttft_s']:.0f} s)", flush=True)
            if rep < n_warm:
                r = run_one(cfg, out, suite="depth", label="code", messages=msgs, max_tokens=512, sampling=sampling,
                            seed=3000 + rep, rep=rep, cache_state="warm", ctx_target=ctx, tok=tok)
                print(f"  depth {ctx:>6} warm rep{rep} cached={r['cached_tokens']} ttft={r['client_ttft_s'] and round(r['client_ttft_s'], 3)} "
                      f"dec={r.get('client_decode_tok_s')}", flush=True)


LONGGEN = {
    "prose": "Write a long, detailed technical handbook (aim for at least 9,000 words) on operating a fleet of "
             "databases in production: replication, backups, failover, upgrades, capacity planning, incident response. "
             "Use many sections and subsections. Do not stop early.",
    "python": "Write a large, complete Python 3.12 project in one reply (aim for at least 1,200 lines): a task-queue "
              "service with a SQLite backend, worker pool, retry policies, a CLI, an HTTP API and a full pytest suite. "
              "Output every file in full. Do not stop early.",
}


def suite_longgen(cfg, out, sampling, tok, lengths):
    """Sustained decode: does the speed hold over 1K, 4K and 10K generated tokens? (actual length is recorded;
    a model may stop before the cap)."""
    for n in lengths:
        for cat, task in LONGGEN.items():
            msgs = [{"role": "system", "content": PREAMBLE}, {"role": "user", "content": task}]
            r = run_one(cfg, out, suite="longgen", label=cat, messages=msgs, max_tokens=n, sampling=sampling,
                        seed=4000 + n, rep=0, ctx_target=n, tok=tok)
            print(f"  longgen {cat:7s} cap={n:>6} ct={r['completion_tokens']} dec={r.get('client_decode_tok_s')} "
                  f"acc={r.get('acceptance')} err={r['error']}", flush=True)


def suite_e2e(cfg, out, reps, sampling, tok, inputs, outputs):
    """Full end-to-end request latency (client, includes HTTP + prefill + decode) at input x output lengths, cold."""
    for n_in in inputs:
        for n_out in outputs:
            for rep in range(reps):
                msgs = [{"role": "system", "content": "You are a senior software engineer."},
                        {"role": "user", "content": corpus(n_in, tok, f"e2e {time.time_ns()} {rep}") + DEPTH_TASK}]
                r = run_one(cfg, out, suite="e2e", label=f"in{n_in}_out{n_out}", messages=msgs, max_tokens=n_out,
                            sampling=sampling, seed=5000 + rep, rep=rep, cache_state="cold", ctx_target=n_in, tok=tok)
                print(f"  e2e in={n_in:>6} out={n_out:>5} rep{rep} total={round(r['client_total_s'], 2)}s ct={r['completion_tokens']} "
                      f"ttft={r['client_ttft_s'] and round(r['client_ttft_s'], 2)} err={r['error']}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--suite", default="decode,depth")
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--warm", type=int, default=2)
    ap.add_argument("--sampling", default="sampled", choices=list(SAMPLING))
    ap.add_argument("--depths", default="1024,4096,16384,32768,65536,125000")
    ap.add_argument("--longgen", default="1024,4096,10240")
    ap.add_argument("--e2e-in", default="1024,8192,32768")
    ap.add_argument("--e2e-out", default="64,256,1024")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    cfg = resolve(a.config)
    tok = tokenizer()
    if any(x in a.suite for x in ("depth", "e2e", "longgen")) and tok is None:
        raise SystemExit("depth suite needs the `tokenizers` package and TOKENIZER_JSON in local.toml")
    day = time.strftime("%Y-%m-%d")
    out_dir = Path(a.out) if a.out else RESULTS / day / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%H%M%S")
    path = out_dir / f"perf_{a.config}_{a.sampling}_{stamp}.jsonl"
    mem_path = work_dir() / "mem" / f"perf_{a.config}_{stamp}.jsonl"
    mem_path.parent.mkdir(parents=True, exist_ok=True)
    meta = {"meta": True, "config": a.config, "engine": cfg["engine"], "track": cfg["track"], "label": cfg["label"],
            "version": engine_version(cfg), "sampling": SAMPLING[a.sampling], "thinking": "off", "suites": a.suite,
            "reps": a.reps, "started": time.strftime("%FT%T%z")}
    with open(path, "w") as out, MemWatch(mem_path, lambda: server_pids(cfg["port"])) as mw:
        out.write(json.dumps(meta) + "\n")
        if "decode" in a.suite:
            suite_decode(cfg, out, a.reps, a.sampling, tok)
        if "e2e" in a.suite:
            suite_e2e(cfg, out, a.reps, a.sampling, tok, [int(x) for x in a.e2e_in.split(",")],
                      [int(x) for x in a.e2e_out.split(",")])
        if "longgen" in a.suite:
            suite_longgen(cfg, out, a.sampling, tok, [int(x) for x in a.longgen.split(",")])
        if "depth" in a.suite:
            suite_depth(cfg, out, a.reps, a.sampling, tok, [int(x) for x in a.depths.split(",")], a.warm)
        out.write(json.dumps({"memory": True, **mw.summary()}) + "\n")
    print("WROTE", path)


if __name__ == "__main__":
    main()
