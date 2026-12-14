"""Aggregate V2 raw records into tables, charts and three separate leaderboards.

Reads   results/<date>/raw/{perf,quality,agent}_*.jsonl  (never the historical folder)
Writes  results/<date>/summary/*.csv, results/<date>/REPORT_TABLES.md, charts/*.png

Statistics: median, min-max and n for every cell; nothing is reported from a single best run.
Track A (same target weights) and Track B (engine-specific 8-bit formats) are never ranked together.
usage: python harness/report.py [DATE ...]   (needs pandas + matplotlib: the repo's .venv-analysis)
"""
from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

import pandas as pd

V2 = Path(__file__).resolve().parent.parent
RES = V2 / "results"
CHARTS = V2 / "charts"
CATS = ["prose", "python", "csharp", "rust", "json", "reasoning", "toolcall"]


def load(dates):
    perf, qual, agent, meta, mem = [], [], [], [], []
    for d in dates:
        for p in sorted((RES / d / "raw").glob("*.jsonl")):
            for line in p.read_text().splitlines():
                r = json.loads(line)
                r["_file"] = p.name
                if r.get("meta"):
                    meta.append(r)
                elif r.get("memory"):
                    r["kind"] = p.name.split("_")[0]
                    r["config"] = p.name.split("_", 1)[1].rsplit("_", 2)[0] if r["kind"] == "perf" else p.name.split("_", 1)[1].rsplit("_", 1)[0]
                    mem.append(r)
                elif p.name.startswith("perf_"):
                    perf.append(r)
                elif p.name.startswith("quality_"):
                    qual.append(r)
                elif p.name.startswith("agent_"):
                    agent.append(r)
    dfs = [pd.DataFrame(x) for x in (perf, qual, agent, meta, mem)]
    if not dfs[0].empty:
        dfs[0] = delivered_tokens(dfs[0])
    return dfs


UNDELIVERED_RATIO = 0.4   # honest engines deliver >= 0.54 of their counted tokens even on tool calls (markup tokens)


def delivered_tokens(perf: pd.DataFrame) -> pd.DataFrame:
    """Rates are computed from tokens the client actually received, never from usage.completion_tokens alone.

    Some engines count tokens in usage that never reach the client (e.g. a tool call cut at the length cap and then
    dropped by the parser). The streaming window then covers only the delivered part and (usage-1)/window becomes a
    misleading rate (observed: 1,039 tok/s). When the locally re-tokenised delivered text is < UNDELIVERED_RATIO of the
    reported count, the record is flagged `undelivered_tokens` and its decode/e2e rates are recomputed from the
    delivered tokens over the whole post-first-token time. The reported value is kept in `*_reported` columns."""
    p = perf.copy()
    if "local_completion_tokens" not in p:
        p["undelivered_tokens"] = False
        return p
    ratio = p.local_completion_tokens / p.completion_tokens
    bad = (ratio < UNDELIVERED_RATIO) & p.completion_tokens.gt(1) & p.local_completion_tokens.notna()
    p["undelivered_tokens"] = bad
    p["client_decode_tok_s_reported"] = p.client_decode_tok_s
    p["client_e2e_tok_s_reported"] = p.get("client_e2e_tok_s")
    win = p.client_total_s - p.client_ttft_s
    p.loc[bad, "client_decode_tok_s"] = ((p.local_completion_tokens - 1) / win).where(win > 0)[bad].round(2)
    if "client_e2e_tok_s" in p:
        p.loc[bad, "client_e2e_tok_s"] = (p.local_completion_tokens / p.client_total_s)[bad].round(2)
    return p


def cell(s: pd.Series, fmt="{:.1f}"):
    s = s.dropna()
    if s.empty:
        return "—"
    if len(s) == 1:
        return fmt.format(s.iloc[0]) + " (n=1)"
    return f"{fmt.format(s.median())} [{fmt.format(s.min())}–{fmt.format(s.max())}] (n={len(s)})"


def md(df: pd.DataFrame) -> str:
    if df.empty:
        return "_no data_\n"
    cols = list(df.columns)
    out = ["| " + " | ".join(map(str, cols)) + " |", "|" + "---|" * len(cols)]
    for _, row in df.iterrows():
        out.append("| " + " | ".join(str(row[c]) for c in cols) + " |")
    return "\n".join(out) + "\n"


def decode_table(perf, sampling):
    d = perf[(perf.suite == "decode") & (perf.sampling == sampling) & perf.error.isna()]
    rows = []
    for (track, cfg), g in d.groupby(["track", "config"]):
        row = {"track": track, "config": cfg, "all (median)": cell(g.client_decode_tok_s)}
        for c in CATS:
            row[c] = cell(g[g.label == c].client_decode_tok_s)
        row["acceptance"] = cell(g.get("acceptance", pd.Series(dtype=float)), "{:.2f}")
        row["_sort"] = g.client_decode_tok_s.median()
        rows.append(row)
    t = pd.DataFrame(rows)
    return t.sort_values(["track", "_sort"], ascending=[True, False]).drop(columns="_sort") if not t.empty else t


def depth_table(perf):
    d = perf[(perf.suite == "depth") & perf.error.isna()]
    rows = []
    for (track, cfg, ctx), g in d.groupby(["track", "config", "ctx_target"]):
        cold, warm = g[g.cache_state == "cold"], g[g.cache_state == "warm"]
        rows.append({"track": track, "config": cfg, "ctx": int(ctx),
                     "prompt tok": int(cold.prompt_tokens.median()) if not cold.empty else "—",
                     "cold TTFT s": cell(cold.client_ttft_s, "{:.2f}"),
                     "prefill tok/s (client)": cell(cold.client_prefill_tok_s, "{:.0f}"),
                     "warm TTFT s": cell(warm.client_ttft_s, "{:.3f}"),
                     "warm cached tok": cell(warm.cached_tokens, "{:.0f}"),
                     "decode at depth tok/s": cell(cold.client_decode_tok_s)})
    return pd.DataFrame(rows).sort_values(["track", "config", "ctx"]) if rows else pd.DataFrame()


def exactness(perf):
    """Greedy, same prompt: do configurations on the same weights produce identical text? Track A (UD-Q8_K_XL) and
    Track X (4-bit) separately. `first diff` = median character offset of the first difference where texts differ.
    Agreement is not proof of distribution preservation; disagreement is not proof of a change (batch shapes in
    speculative verification legitimately flip greedy near-ties)."""
    if "text_sha256" not in perf:
        return pd.DataFrame()
    rows = []
    for track in ("A", "X"):
        g = perf[(perf.sampling == "greedy") & (perf.suite == "decode") & (perf.track == track) & perf.text_sha256.notna()]
        if g.empty:
            continue
        piv = g.pivot_table(index="label", columns="config", values="text_sha256", aggfunc="first")
        txt = g.pivot_table(index="label", columns="config", values="text", aggfunc="first")
        for a, b in itertools.combinations(piv.columns, 2):
            both = piv[[a, b]].dropna()
            if not len(both):
                continue
            diffs = []
            for lab in both.index:
                if both.loc[lab, a] != both.loc[lab, b]:
                    x, y = txt.loc[lab, a], txt.loc[lab, b]
                    diffs.append(next((i for i, (p, q) in enumerate(zip(x, y)) if p != q), min(len(x), len(y))))
            rows.append({"track": track, "config A": a, "config B": b,
                         "identical": f"{int((both[a] == both[b]).sum())}/{len(both)}",
                         "first diff (chars, median)": int(pd.Series(diffs).median()) if diffs else "—"})
    return pd.DataFrame(rows)


def quality_table(q):
    if q.empty:
        return q
    rows = []
    for cfg, g in q.groupby("config"):
        row = {"config": cfg, "total": f"{int(g['pass'].sum())}/{len(g)}"}
        for cat, gc in g.groupby("category"):
            row[cat] = f"{int(gc['pass'].sum())}/{len(gc)}"
        row["loop suspects"] = int(g.get("loop_suspect", pd.Series(dtype=bool)).fillna(False).sum())
        rows.append(row)
    return pd.DataFrame(rows).fillna("—")


def agent_table(a):
    if a.empty:
        return a
    rows = []
    for (track, cfg, task), g in a.groupby(["track", "config", "task"]):
        rows.append({"track": track, "config": cfg, "task": task,
                     "pass (hidden tests)": f"{int(g.all_tests_pass.sum())}/{len(g)}",
                     "tampered": int(g.tests_tampered.sum()),
                     "wall s": cell(g.wall_s), "tool calls": cell(g.tool_calls, "{:.0f}"),
                     "tool errors": cell(g.tool_errors, "{:.0f}"), "output tokens": cell(g.output_tokens, "{:.0f}"),
                     "max context": cell(g.max_context_tokens, "{:.0f}")})
    return pd.DataFrame(rows)


def _pick(g, col, best_high):
    """Winner + runner-up by median; 'tie' when the runner-up's median lies inside the winner's min-max range."""
    st = g.groupby("config")[col].agg(["median", "min", "max", "count"]).dropna()
    st = st.sort_values("median", ascending=not best_high)
    if st.empty:
        return None
    w = st.iloc[0]
    tie = len(st) > 1 and w["min"] <= st.iloc[1]["median"] <= w["max"]
    return st, tie


def winners(perf):
    """Per-workload winner within each track (never across tracks): highest median client decode for each decode
    category, lowest median cold TTFT for each depth, lowest median end-to-end latency for each e2e cell."""
    rows = []
    ok = perf[perf.error.isna()]
    for track, t in ok.groupby("track"):
        d = t[(t.suite == "decode") & (t.sampling == "sampled")]
        for cat, g in d.groupby("label"):
            r = _pick(g, "client_decode_tok_s", True)
            if r:
                st, tie = r
                rows.append({"track": track, "workload": f"decode {cat}", "winner": st.index[0], "value": f"{st.iloc[0]['median']:.1f} tok/s (n={int(st.iloc[0]['count'])})",
                             "runner-up": f"{st.index[1]} ({st.iloc[1]['median']:.1f})" if len(st) > 1 else "—", "separation": "tie (within spread)" if tie else "outside spread (n=3; not a significance test)"})
        dd = t[(t.suite == "depth") & (t.cache_state == "cold")]
        for ctx, g in dd.groupby("ctx_target"):
            r = _pick(g, "client_ttft_s", False)
            if r:
                st, tie = r
                rows.append({"track": track, "workload": f"cold TTFT {int(ctx)} tok", "winner": st.index[0], "value": f"{st.iloc[0]['median']:.2f} s (n={int(st.iloc[0]['count'])})",
                             "runner-up": f"{st.index[1]} ({st.iloc[1]['median']:.2f})" if len(st) > 1 else "—", "separation": "tie (within spread)" if tie else "outside spread (n=3; not a significance test)"})
        e = t[t.suite == "e2e"]
        for lab, g in e.groupby("label"):
            r = _pick(g, "client_total_s", False)
            if r:
                st, tie = r
                rows.append({"track": track, "workload": f"e2e {lab}", "winner": st.index[0], "value": f"{st.iloc[0]['median']:.2f} s (n={int(st.iloc[0]['count'])})",
                             "runner-up": f"{st.index[1]} ({st.iloc[1]['median']:.2f})" if len(st) > 1 else "—", "separation": "tie (within spread)" if tie else "outside spread (n=3; not a significance test)"})
    return pd.DataFrame(rows)


def e2e_table(perf):
    e = perf[(perf.suite == "e2e") & perf.error.isna()]
    rows = []
    for (track, cfg, lab), g in e.groupby(["track", "config", "label"]):
        rows.append({"track": track, "config": cfg, "input/output": lab, "total s": cell(g.client_total_s, "{:.2f}"),
                     "TTFT s": cell(g.client_ttft_s, "{:.2f}"), "completion tok": cell(g.completion_tokens, "{:.0f}")})
    return pd.DataFrame(rows)


def longgen_table(perf):
    lg = perf[(perf.suite == "longgen") & perf.error.isna()]
    rows = []
    for (track, cfg, cap, lab), g in lg.groupby(["track", "config", "ctx_target", "label"]):
        rows.append({"track": track, "config": cfg, "cap": int(cap), "content": lab,
                     "generated tok": int(g.completion_tokens.median()), "decode tok/s": cell(g.client_decode_tok_s),
                     "e2e tok/s": cell(g.client_e2e_tok_s), "early EOS": int(g.early_eos.sum()) if "early_eos" in g else "—",
                     "loop": int(g.loop_suspect.sum()) if "loop_suspect" in g else "—"})
    return pd.DataFrame(rows)


def failures_table(perf, qual):
    rows = []
    for cfg, g in perf.groupby("config"):
        skipped = g.error.astype(str).str.startswith("skipped")
        rows.append({"source": "perf", "config": cfg, "requests": int((~skipped).sum()),
                     "failed (error)": int((g.error.notna() & ~skipped).sum()), "skipped (time budget)": int(skipped.sum()),
                     "early EOS": int(g.get("early_eos", pd.Series(dtype=bool)).fillna(False).sum()),
                     "loop suspect": int(g.get("loop_suspect", pd.Series(dtype=bool)).fillna(False).sum()),
                     "incomplete": int(g.get("incomplete", pd.Series(dtype=bool)).fillna(False).sum()),
                     "hit length cap": int((g.finish_reason == "length").sum()),
                     "undelivered tokens": int(g.get("undelivered_tokens", pd.Series(dtype=bool)).fillna(False).sum()),
                     "tool call expected, none delivered": int(((g.label == "toolcall") & (g.suite == "decode") & (g.tool_calls == 0)).sum())})
    if not qual.empty:
        for cfg, g in qual.groupby("config"):
            rows.append({"source": "quality", "config": cfg, "requests": len(g), "failed (error)": int(g.error.notna().sum()),
                         "early EOS": "—", "loop suspect": int(g.get("loop_suspect", pd.Series(dtype=bool)).fillna(False).sum()),
                         "incomplete": int((~g.finish_reason.isin(["stop", "length", "tool_calls"])).sum()),
                         "hit length cap": int((g.finish_reason == "length").sum())})
    return pd.DataFrame(rows)


def speed_vs_quality(perf, qual):
    if qual.empty:
        return pd.DataFrame()
    d = perf[(perf.suite == "decode") & (perf.sampling == "sampled") & perf.error.isna()]
    sp = d.groupby(["track", "config"]).client_decode_tok_s.median().rename("decode tok/s (median)")
    q = qual[qual.get("visibility", pd.Series("public", index=qual.index)) == "public"]
    qp = q.groupby("config")["pass"].agg(["sum", "count"])
    out = sp.reset_index().merge(qp.reset_index(), on="config", how="inner")
    out["public quality"] = (out["sum"] / out["count"]).map(lambda x: f"{x:.1%}") + " (" + out["sum"].astype(int).astype(str) + "/" + out["count"].astype(str) + ")"
    return out[["track", "config", "decode tok/s (median)", "public quality"]].sort_values("decode tok/s (median)", ascending=False)


def charts(perf, agent):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    CHARTS.mkdir(exist_ok=True)
    d = perf[(perf.suite == "decode") & (perf.sampling == "sampled") & perf.error.isna()]
    for track in sorted(d.track.unique()):
        dt = d[d.track == track]
        med = dt.groupby(["config", "label"]).client_decode_tok_s.median().unstack().reindex(columns=CATS)
        order = med.median(axis=1).sort_values(ascending=False).index
        ax = med.loc[order].T.plot(kind="bar", figsize=(12, 5), width=0.85)
        ax.set_ylabel("client-observed decode tok/s (median)")
        ax.set_title(f"Track {track}: decode by content category (T=1.0, thinking off, 512 tokens)")
        ax.legend(fontsize=7, ncol=2)
        plt.tight_layout()
        plt.savefig(CHARTS / f"v2_track{track}_decode_by_category.png", dpi=130)
        plt.close()
    dd = perf[(perf.suite == "depth") & (perf.cache_state == "cold") & perf.error.isna()]
    if not dd.empty:
        fig, ax = plt.subplots(figsize=(9, 5))
        for cfg, g in dd.groupby("config"):
            s = g.groupby("ctx_target").client_ttft_s.median()
            ax.plot(s.index / 1000, s.values, marker="o", label=cfg)
        ax.set_xlabel("prompt tokens (thousands)")
        ax.set_ylabel("cold TTFT s (median)")
        ax.set_title("Time to first token vs prompt length (cold, nothing cached)")
        ax.legend(fontsize=7)
        plt.tight_layout()
        plt.savefig(CHARTS / "v2_ttft_vs_depth.png", dpi=130)
        plt.close()
    if not agent.empty:
        piv = agent.groupby(["config", "task"]).wall_s.median().unstack()
        ax = piv.plot(kind="barh", figsize=(10, 5))
        ax.set_xlabel("median wall time per task, s (Pi, thinking low)")
        ax.set_title("Track C: agentic coding wall time")
        plt.tight_layout()
        plt.savefig(CHARTS / "v2_trackC_agent_wall.png", dpi=130)
        plt.close()


def main():
    dates = sys.argv[1:] or sorted(p.name for p in RES.iterdir() if p.is_dir() and p.name[:2] == "20")
    perf, qual, agent, meta, mem = load(dates)
    out = RES / dates[-1]
    (out / "summary").mkdir(parents=True, exist_ok=True)
    parts = [f"# V2 result tables ({', '.join(dates)})\n",
             "Generated by `harness/report.py` from raw records. Cells: median [min–max] (n). "
             "All rates client-observed unless the column says otherwise.\n"]
    tables = {}
    if not perf.empty:
        tables["decode_sampled"] = decode_table(perf, "sampled")
        tables["decode_greedy"] = decode_table(perf, "greedy")
        tables["depth"] = depth_table(perf)
        tables["exactness_greedy"] = exactness(perf)
        tables["winners"] = winners(perf)
        tables["e2e"] = e2e_table(perf)
        tables["longgen"] = longgen_table(perf)
        tables["failures"] = failures_table(perf, qual)
        tables["speed_vs_quality"] = speed_vs_quality(perf, qual)
    tables["quality"] = quality_table(qual)
    tables["agent"] = agent_table(agent)
    if not mem.empty:
        suites = {r["_file"]: r.get("suites") for _, r in meta.iterrows()} if not meta.empty else {}
        mem = mem.assign(suite=mem._file.map(suites).fillna(mem.kind))
        tables["memory"] = mem[[c for c in ("kind", "config", "suite", "peak_wired_gb", "peak_compressor_gb", "swapouts_delta",
                                            "pressure_levels", "gpu_util_mean_pct", "server_cpu_mean_pct") if c in mem]]
    titles = {"decode_sampled": "Decode by category, sampled (T=1.0), tok/s", "decode_greedy": "Decode by category, greedy, tok/s",
              "depth": "Context depth (thinking off, 512 output tokens)", "exactness_greedy": "Greedy text agreement on the same weights (Track A, Track X; agreement is not a proof of distribution preservation)",
              "quality": "Quality suite (pass/total)",
              "winners": "Per-workload winners by median (within each track; n=3 per cell, descriptive only)", "e2e": "End-to-end request latency (input x output tokens, cold)",
              "longgen": "Sustained generation (1K / 4K / 10K output-token caps)", "failures": "Failed requests, early EOS, loops, incomplete outputs",
              "speed_vs_quality": "Speed vs quality (public set)", "agent": "Track C: Pi agentic coding", "memory": "Peak SYSTEM-WIDE wired memory per run (OS + all processes + engine; compare only rows of the same suite, i.e. the same context depth)"}
    for k, t in tables.items():
        if isinstance(t, pd.DataFrame) and not t.empty:
            t.to_csv(out / "summary" / f"{k}.csv", index=False)
        parts += [f"\n## {titles[k]}\n", md(t) if isinstance(t, pd.DataFrame) else "_no data_\n"]
    (out / "REPORT_TABLES.md").write_text("\n".join(parts))
    if not perf.empty:
        charts(perf, agent)
    print("wrote", out / "REPORT_TABLES.md")


if __name__ == "__main__":
    main()
