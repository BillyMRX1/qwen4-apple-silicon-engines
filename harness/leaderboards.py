"""Five V2 leaderboards plus the derived rankings, from the same raw records as report.py.

  1. Same-weight Q8        Track A only: every engine runs the identical unsloth UD-Q8_K_XL GGUF
  2. High-precision formats Tracks A + B: 8-bit-class weights, each engine in its own format
  3. Max speed             every configuration, any weight format (Q4 included), quality shown next to speed
  4. Agentic               Track C: Pi coding tasks graded by hidden tests
  5. Quality-adjusted      decode x public-quality pass rate, only where quality was measured

Derived rankings: long context (cold TTFT at ~125K + decode at depth + 120K needle), memory efficiency
(decode per GB of peak wired memory). Rates are client-observed and computed from delivered tokens (report.py).
usage: python harness/leaderboards.py   (writes results/<latest>/LEADERBOARDS.md and summary/leaderboard_*.csv)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from report import RES, load, md  # noqa: E402

WEIGHTS = {  # configuration -> weights actually served
    "llama-prod-mtp": "UD-Q8_K_XL GGUF", "llama-up-nospec": "UD-Q8_K_XL GGUF", "llama-up-mtp": "UD-Q8_K_XL GGUF",
    "llama-up-dflash2-incoai": "UD-Q8_K_XL GGUF", "llama-up-dflash2-incoai-prob": "UD-Q8_K_XL GGUF",
    "llama-up-dflash2-radixark": "UD-Q8_K_XL GGUF", "splash-incoai": "UD-Q8_K_XL GGUF",
    "splash-radixark": "UD-Q8_K_XL GGUF", "splash-incoai-bf16kv": "UD-Q8_K_XL GGUF",
    "omlx-oq8e-dflash2": "oQ8e (MLX 8-bit)", "omlx-oq8e-nospec": "oQ8e (MLX 8-bit)",
    "dankattn-prime": "DankAttn Prime pack (8-bit class)", "mtplx-oq": "MTPLX Optimized-Quality (8-bit class)",
    "tokspur-q4k-speed": "ggml-org Q4_K GGUF", "tokspur-q4k-dflash2": "ggml-org Q4_K GGUF",
    "tokspur-q4k-direct": "ggml-org Q4_K GGUF", "splash-q4k-incoai": "ggml-org Q4_K GGUF",
    "llama-up-q4k-mtp": "ggml-org Q4_K GGUF", "llama-up-q4k-nospec": "ggml-org Q4_K GGUF",
    "mometal-mlx4-dflash2": "mlx-community 4-bit", "omlx-mlx4-dflash2": "mlx-community 4-bit",
    "uzu-mirai-m": "trymirai M (4-bit class)",
}


def _med(s):
    s = s.dropna()
    return float(s.median()) if len(s) else float("nan")


def wilson(k: int, n: int, z: float = 1.96) -> str:
    if not n:
        return "—"
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return f"{c - h:.1%}–{c + h:.1%}"


def private_core() -> pd.DataFrame:
    rows = []
    for f in sorted((RES.parent / "private" / "results").glob("20*/quality_*.jsonl")):
        for line in f.read_text().splitlines():
            r = json.loads(line)
            if "pass" in r:
                rows.append({"config": r["config"], "pass": bool(r["pass"])})
    return pd.DataFrame(rows)


def base_metrics(perf, qual, agent, mem, meta):
    ok = perf[perf.error.isna()]
    rows = []
    for (track, cfg), g in ok.groupby(["track", "config"]):
        dec = g[(g.suite == "decode") & (g.sampling == "sampled")]
        gre = g[(g.suite == "decode") & (g.sampling == "greedy")]
        dep = g[(g.suite == "depth") & (g.cache_state == "cold")]
        deep = dep[dep.ctx_target == dep.ctx_target.max()] if not dep.empty else dep
        r = {"track": track, "config": cfg, "weights": WEIGHTS.get(cfg, "?"),
             "decode tok/s": _med(dec.client_decode_tok_s), "n": len(dec),
             "decode min": dec.client_decode_tok_s.min(), "decode max": dec.client_decode_tok_s.max(),
             "greedy tok/s": _med(gre.client_decode_tok_s),
             "TTFT 4K s": _med(dep[dep.ctx_target == 4096].client_ttft_s),
             "TTFT 32K s": _med(dep[dep.ctx_target == 32768].client_ttft_s),
             "deepest ctx": f"{int(deep.ctx_target.max()):,}" if not deep.empty else "—",
             "TTFT deepest s": _med(deep.client_ttft_s), "decode at deepest": _med(deep.client_decode_tok_s),
             "undelivered": int(g.get("undelivered_tokens", pd.Series(dtype=bool)).fillna(False).sum()),
             "missing tool calls": int(((dec.label == "toolcall") & (dec.tool_calls == 0)).sum()),
             "loops": int(g.get("loop_suspect", pd.Series(dtype=bool)).fillna(False).sum()),
             "errors": int((perf[perf.config == cfg].error.notna() & ~perf[perf.config == cfg].error.astype(str).str.startswith("skipped")).sum())}
        rows.append(r)
    m = pd.DataFrame(rows)
    if m.empty:
        return m
    if not qual.empty:
        pub = qual[qual.get("visibility", pd.Series("public", index=qual.index)) == "public"]
        core = private_core()   # aggregate pass/fail only; task text never leaves private
        needle = pub[pub.category.astype(str).str.contains("needle", na=False)]
        for name, src in (("public", pub), ("private", core)):
            if src.empty:
                continue
            agg = src.groupby("config")["pass"].agg(["sum", "count"])
            m[f"{name} pass"] = m.config.map(agg["sum"] / agg["count"])
            m[f"{name} n"] = m.config.map(agg["count"]).astype("Int64")
            m[f"{name} 95% CI"] = m.config.map({c: wilson(int(r["sum"]), int(r["count"])) for c, r in agg.iterrows()})
        if not needle.empty:
            nd = needle[needle.task.astype(str).str.contains("120", na=False)].groupby("config")["pass"].mean()
            m["needle 120K"] = m.config.map(nd)
    if not agent.empty:
        ag = agent.groupby("config").agg(agent_pass=("all_tests_pass", "mean"), agent_n=("all_tests_pass", "size"),
                                         tampered=("tests_tampered", "sum"))
        wall = agent.groupby(["config", "task"]).wall_s.median().groupby("config").sum()
        m["agent pass"] = m.config.map(ag.agent_pass)
        k = agent.groupby("config").all_tests_pass.sum()
        m["agent passed"] = m.config.map({c: f"{int(k[c])}/{int(ag.agent_n[c])}" for c in ag.index})
        m["agent 95% CI"] = m.config.map({c: wilson(int(k[c]), int(ag.agent_n[c])) for c in ag.index})
        m["agent n"] = m.config.map(ag.agent_n).astype("Int64")
        m["agent tampered"] = m.config.map(ag.tampered).astype("Int64")
        m["agent wall s (sum of task medians)"] = m.config.map(wall)
    if not mem.empty and "peak_wired_gb" in mem:
        pm = matched_memory(mem, meta)
        for col in pm.columns:
            m[col] = m.config.map(pm[col])
        m["swapouts"] = m.config.map(mem.groupby("config").swapouts_delta.max()) if "swapouts_delta" in mem else None
    return m


def matched_memory(mem: pd.DataFrame, meta: pd.DataFrame) -> pd.DataFrame:
    """Peak SYSTEM-WIDE wired memory per configuration, split by the suite (and therefore context depth) of the run.

    Every raw perf file runs one suite and ends with a memory record sampled at 1 Hz from `vm_stat` for the whole
    machine (OS, other processes and the engine). Peaks are therefore comparable only between runs of the same suite:
      decode suite  prompts <= ~1.2K tokens, 512 generated tokens        (every configuration ran it)
      depth suite   cold prompts at 4K, 32K, 64K and ~125K tokens        (configurations that reached ~125K)
    The longgen and e2e suites ran only for finalists; Splash's prefix cache grows there (64.4 GB peak during e2e),
    so their peaks are reported separately and never ranked."""
    suites = {r["_file"]: r.get("suites") for _, r in meta.iterrows()} if not meta.empty else {}
    p = mem[mem.kind == "perf"].copy()
    p["suite"] = p._file.map(suites)
    out = pd.DataFrame(index=sorted(p.config.unique()))
    out["peak wired GB, decode suite"] = p[p.suite == "decode"].groupby("config").peak_wired_gb.max()
    dep = p[p.suite == "depth"].groupby("config").peak_wired_gb.max()
    out["peak wired GB, depth suite to 125K"] = dep
    out["peak wired GB, any suite"] = p.groupby("config").peak_wired_gb.max()
    return out


def fmt(df, cols):
    out = df[[c for c in cols if c in df]].copy()
    for c in out:
        if out[c].dtype.kind == "f":
            if "pass" in c or c == "needle 120K":
                out[c] = out[c].map(lambda x: "—" if pd.isna(x) else f"{x:.1%}")
            else:
                out[c] = out[c].map(lambda x: "—" if pd.isna(x) else (f"{x:.2f}" if abs(x) < 10 else f"{x:.1f}"))
        elif out[c].dtype.kind not in "iub":
            out[c] = out[c].map(lambda x: "—" if pd.isna(x) else x).astype(object)
    out.insert(0, "#", range(1, len(out) + 1))
    return out


def spread(m):
    return m["decode tok/s"].map("{:.1f}".format) + " [" + m["decode min"].map("{:.0f}".format) + "–" + \
        m["decode max"].map("{:.0f}".format) + "] (n=" + m["n"].astype(str) + ")"


def main():
    dates = sorted(p.name for p in RES.iterdir() if p.is_dir() and p.name[:2] == "20")
    perf, qual, agent, meta, mem = load(dates)
    out = RES / dates[-1]
    (out / "summary").mkdir(parents=True, exist_ok=True)
    m = base_metrics(perf, qual, agent, mem, meta)
    m = m[m.n > 0].copy()
    m["decode median [min–max] (n)"] = spread(m)
    speed_cols = ["config", "weights", "decode median [min–max] (n)", "greedy tok/s", "TTFT 32K s", "deepest ctx", "TTFT deepest s",
                  "public pass", "private pass", "agent passed", "undelivered", "missing tool calls", "loops", "errors"]
    boards = {}
    boards["1_same_weight_q8"] = ("Same-weight Q8 (Track A: identical UD-Q8_K_XL weights; engine and drafter differ)",
                                  fmt(m[m.track == "A"].sort_values("decode tok/s", ascending=False), speed_cols))
    boards["2_high_precision"] = ("High-precision formats (Tracks A + B: 8-bit-class weights, engine-specific formats)",
                                  fmt(m[m.track.isin(["A", "B"])].sort_values("decode tok/s", ascending=False), speed_cols))
    boards["3_max_speed"] = ("Max speed (any weight format; Q4 included; quality shown alongside, never hidden)",
                             fmt(m.sort_values("decode tok/s", ascending=False), speed_cols))
    if "agent pass" in m:
        a = m[m["agent pass"].notna()].sort_values(["agent pass", "agent wall s (sum of task medians)"], ascending=[False, True])
        boards["4_agentic"] = ("Agentic (Track C: Pi, hidden tests, 4 tasks x 3 runs = 12 per configuration; ranked by pass rate, then total wall time. With n = 12, 11/12 vs 12/12 is not statistically distinguishable (Fisher exact p = 1.0), and that does NOT show the configurations are equally reliable: read the 95% interval)",
                               fmt(a, ["config", "weights", "agent passed", "agent 95% CI", "agent wall s (sum of task medians)",
                                       "agent tampered", "decode tok/s", "public pass"]))
    if "public pass" in m:
        q = m[m["public pass"].notna()].copy()
        best = q["public pass"].max()
        q["quality-adjusted tok/s"] = q["decode tok/s"] * q["public pass"]
        q["quality vs best (pp)"] = ((q["public pass"] - best) * 100).round(1)
        q = q.sort_values("quality-adjusted tok/s", ascending=False)
        boards["5_quality_adjusted"] = ("Quality-adjusted (EXPERIMENTAL HEURISTIC: decode x public pass rate. Not a validated measure of intelligence, usefulness or productivity; it ignores latency, agent results and the confidence intervals. 'vs best' in percentage points)",
                                        fmt(q, ["config", "weights", "quality-adjusted tok/s", "decode tok/s", "public pass",
                                                "public 95% CI", "quality vs best (pp)", "private pass", "private 95% CI", "agent pass"]))
    lc = m[m["TTFT deepest s"].notna() & (m["deepest ctx"] == "125,000")].sort_values("TTFT deepest s")
    boards["r_long_context"] = ("Long context (cold TTFT at the deepest depth ~125K; lower is better)",
                                fmt(lc, ["config", "weights", "deepest ctx", "TTFT deepest s", "decode at deepest",
                                         "TTFT 32K s", "needle 120K"]))
    if "peak wired GB, decode suite" in m:
        me = m[m["peak wired GB, decode suite"].notna()].copy()
        me["decode per wired GB"] = me["decode tok/s"] / me["peak wired GB, decode suite"]
        boards["r_memory_decode"] = (
            "Memory at matched depth A: decode suite (prompts <= ~1.2K tokens). Peak SYSTEM-WIDE wired memory "
            "(OS + all processes + engine, 1 Hz), so it is an upper bound on the engine's own footprint",
            fmt(me.sort_values("decode per wired GB", ascending=False),
                ["config", "weights", "peak wired GB, decode suite", "decode tok/s", "decode per wired GB", "swapouts"]))
        md_ = m[m["peak wired GB, depth suite to 125K"].notna() & (m["deepest ctx"] == "125,000")].copy()
        md_["growth to 125K GB"] = md_["peak wired GB, depth suite to 125K"] - md_["peak wired GB, decode suite"]
        boards["r_memory_depth"] = (
            "Memory at matched depth B: depth suite (cold prompts to ~125K tokens; only configurations that reached "
            "125K). Peak SYSTEM-WIDE wired memory. llama.cpp and Tokspur allocate the KV cache for the configured "
            "context at start-up, so they show almost no growth; the other engines grow with the prompt",
            fmt(md_.sort_values("peak wired GB, depth suite to 125K"),
                ["config", "weights", "peak wired GB, decode suite", "peak wired GB, depth suite to 125K",
                 "growth to 125K GB", "decode at deepest"]))
    parts = [f"# V2 leaderboards ({', '.join(dates)})\n",
             "Generated by `harness/leaderboards.py` from the raw records; regenerate with "
             "`.venv-analysis/bin/python harness/leaderboards.py`. Speed ranks never imply equal quality: read the "
             "pass columns.\n",
             "How to read the numbers:\n",
             "- **Every rate here is client-observed**: timed by the benchmark client from the first to the last streamed "
             "token and computed from tokens the client actually received. No engine's internal timer is used in these "
             "tables (engine-timer figures appear only in REPORT.md, labelled as such).",
             "- **decode median [min–max] (n)**: the **median** over n requests (sampled, T 1.0, 512 tokens, 7 content "
             "categories x 3). The bracket gives the slowest and fastest **single request**; the max is a peak, not a "
             "typical rate. Rankings use the median.",
             "- **greedy tok/s**: median over the 7 categories at T 0 (one request each).",
             "- **TTFT**: cold time to first token in seconds, median of the cold repetitions at that prompt length. "
             "\"deepest ctx\" is the longest prompt actually tested (not the configured context capacity).",
             "- **pass columns**: share of graded items or agent runs passed, with Wilson 95% intervals where shown.",
             "- **public pass** is reproducible: 132 graded items per configuration from tasks committed in `tasks/public/` "
             "and `harness/quality.py`, with every per-item record in `results/*/raw/quality_*.jsonl`.",
             "- **private pass** is an **aggregate score from an unpublished task set** (90 items per configuration). "
             "Its tasks and per-item records are not in this repository, so it cannot be reproduced or audited from "
             "here; treat it as supplementary.\n"]
    for k, (title, t) in boards.items():
        t.to_csv(out / "summary" / f"leaderboard_{k}.csv", index=False)
        parts += [f"\n## {title}\n", md(t)]
    (out / "LEADERBOARDS.md").write_text("\n".join(parts))
    print("wrote", out / "LEADERBOARDS.md")


if __name__ == "__main__":
    main()
