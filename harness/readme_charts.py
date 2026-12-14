"""README charts for V2, drawn from the same raw records and metrics as leaderboards.py (no inference).

Writes v2/charts/readme_*.png:
  readme_decode.png          median decode per configuration, min-max whiskers, coloured by weight class
  readme_speed_quality.png   median decode vs public pass rate with Wilson 95% intervals
  readme_ttft_depth.png      cold time to first token vs prompt length (log scale)
  readme_memory.png          peak system-wide wired memory at matched depth (short prompts, ~125K)
  readme_agent.png           Pi agent wall time (sum of task medians) with passes out of 12
usage: .venv-analysis/bin/python v2/harness/readme_charts.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from leaderboards import base_metrics  # noqa: E402
from report import CHARTS, RES, load  # noqa: E402

# Validated categorical slots 1-3 (light surface); three classes, so all-pairs safe for the scatter.
CLASS_COLOR = {"Q8 GGUF (identical weights)": "#257de0", "8-bit engine format": "#f47230", "4-bit": "#00b894"}
TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({"font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": TEXT, "xtick.color": TEXT2,
                     "ytick.color": TEXT2, "text.color": TEXT, "axes.spines.top": False, "axes.spines.right": False,
                     "savefig.dpi": 160, "savefig.bbox": "tight", "figure.facecolor": "white"})
NOTE = "Mac Studio M5 Max 40-core GPU, 128 GB · Qwen4-35B-A3B · batch 1 · client-observed"


def wclass(w: str) -> str:
    if w.startswith("UD-Q8"):
        return "Q8 GGUF (identical weights)"
    return "4-bit" if ("4-bit" in w or "Q4_K" in w) else "8-bit engine format"


def legend(ax, loc="lower right"):
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=c, label=k) for k, c in CLASS_COLOR.items()], frameon=False, loc=loc)


def foot(fig, extra=""):
    fig.text(0.0, -0.02, NOTE + (" · " + extra if extra else ""), color=TEXT2, fontsize=8, ha="left")


def decode(m):
    d = m.sort_values("decode tok/s")
    fig, ax = plt.subplots(figsize=(9, 7.5))
    y = range(len(d))
    cols = [CLASS_COLOR[wclass(w)] for w in d.weights]
    ax.barh(list(y), d["decode tok/s"], color=cols, height=0.7)
    ax.hlines(list(y), d["decode min"], d["decode max"], color=TEXT2, lw=1)
    for i, (v, hi) in enumerate(zip(d["decode tok/s"], d["decode max"])):
        ax.text(max(v, hi) + 4, i, f"{v:.0f}", va="center", fontsize=8.5)
    ax.set_yticks(list(y), d.config)
    ax.set_xlabel("decode tok/s: bar = median of 21 requests, line = slowest to fastest single request")
    ax.set_title("Decode speed by configuration (sampled T 1.0, 512 tokens, 7 categories × 3)", loc="left")
    ax.grid(axis="x", color=GRID)
    ax.set_axisbelow(True)
    legend(ax)
    foot(fig, "speed only: read quality before choosing")
    fig.savefig(CHARTS / "readme_decode.png")
    plt.close(fig)


LABEL_LEFT = {"omlx-oq8e-dflash2", "tokspur-q4k-speed", "mtplx-oq"}


def speed_quality(m):
    q = m[m["public pass"].notna()]
    fig, ax = plt.subplots(figsize=(9, 6))
    for _, r in q.iterrows():
        lo, hi = (float(x.strip("%")) for x in r["public 95% CI"].split("–"))
        p = r["public pass"] * 100
        c = CLASS_COLOR[wclass(r.weights)]
        ax.errorbar(r["decode tok/s"], p, yerr=[[p - lo], [hi - p]], fmt="o", ms=8, color=c, ecolor=c, elinewidth=1,
                    capsize=3, mec="white", mew=2)
        left = r.config in LABEL_LEFT
        ax.annotate(r.config, (r["decode tok/s"], p), xytext=(-6 if left else 6, 4), textcoords="offset points",
                    fontsize=8, ha="right" if left else "left")
    ax.set_xlabel("decode tok/s (median, client-observed)")
    ax.set_ylabel("public quality pass rate, % (132 items, Wilson 95% interval)")
    ax.set_title("Speed vs quality: faster 4-bit setups score lower on the public set", loc="left")
    ax.grid(color=GRID)
    ax.set_axisbelow(True)
    legend(ax, "lower left")
    foot(fig, "2 repetitions per item: overlapping intervals are not separable")
    fig.savefig(CHARTS / "readme_speed_quality.png")
    plt.close(fig)


REPS = {"splash-incoai": "Splash Q8", "splash-q4k-incoai": "Splash Q4_K", "omlx-oq8e-dflash2": "oMLX oQ8e",
        "mtplx-oq": "MTPLX", "dankattn-prime": "DankAttn", "mometal-mlx4-dflash2": "mometal 4-bit",
        "llama-up-mtp": "llama.cpp Q8 + MTP", "tokspur-q4k-speed": "Tokspur Q4_K"}
LINE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]


def ttft(perf):
    dep = perf[(perf.suite == "depth") & (perf.cache_state == "cold") & perf.error.isna()]
    fig, ax = plt.subplots(figsize=(9, 6))
    ends = []
    for (cfg, name), col in zip(REPS.items(), LINE):
        g = dep[dep.config == cfg].groupby("ctx_target").client_ttft_s.median()
        if g.empty:
            continue
        ax.plot(g.index / 1000, g.values, "-o", color=col, lw=2, ms=4, label=name)
        ends.append((g.values[-1], name, col))
    ax.set_yscale("log")
    ax.set_xlabel("prompt length, thousand tokens (longest tested ~125K)")
    ax.set_ylabel("cold time to first token, s (median of 3, log scale)")
    ax.set_title("Prompt processing: cold time to first token vs prompt length", loc="left")
    ax.grid(color=GRID, which="both")
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="lower right")
    foot(fig)
    fig.savefig(CHARTS / "readme_ttft_depth.png")
    plt.close(fig)


def memory(m):
    d = m[m["peak wired GB, depth suite to 125K"].notna() & (m["deepest ctx"] == "125,000")]
    d = d.sort_values("peak wired GB, depth suite to 125K")
    fig, ax = plt.subplots(figsize=(9, 6.5))
    y = list(range(len(d)))
    ax.barh([i + 0.19 for i in y], d["peak wired GB, decode suite"], height=0.36, color="#84b9f3",
            label="short prompts (≤1.2K tokens)")
    ax.barh([i - 0.19 for i in y], d["peak wired GB, depth suite to 125K"], height=0.36, color="#1b64be",
            label="cold prompts up to ~125K tokens")
    for i, v in zip(y, d["peak wired GB, depth suite to 125K"]):
        ax.text(v + 0.8, i - 0.19, f"{v:.1f}", va="center", fontsize=8)
    ax.set_yticks(y, d.config)
    ax.set_xlabel("peak SYSTEM-WIDE wired memory, GB (OS + all processes + engine; upper bound on the engine)")
    ax.set_title("Memory at matched context depth", loc="left")
    ax.grid(axis="x", color=GRID)
    ax.set_axisbelow(True)
    ax.legend(frameon=False, loc="lower right")
    foot(fig, "llama.cpp and Tokspur pre-allocate the KV cache, so they barely grow")
    fig.savefig(CHARTS / "readme_memory.png")
    plt.close(fig)


def agent(m):
    a = m[m["agent passed"].notna()].sort_values("agent wall s (sum of task medians)", ascending=False)
    fig, ax = plt.subplots(figsize=(9, 5.5))
    y = list(range(len(a)))
    ax.barh(y, a["agent wall s (sum of task medians)"], color=[CLASS_COLOR[wclass(w)] for w in a.weights], height=0.7)
    for i, (v, k) in enumerate(zip(a["agent wall s (sum of task medians)"], a["agent passed"])):
        ax.text(v + 1.5, i, f"{v:.0f} s · passed {k}", va="center", fontsize=8.5)
    ax.set_yticks(y, a.config)
    ax.set_xlim(0, a["agent wall s (sum of task medians)"].max() * 1.3)
    ax.set_xlabel("Pi agent wall time, s (sum over 4 tasks of the median of 3 runs; lower is faster)")
    ax.set_title("Agentic coding (Pi 1.9.1, hidden tests)", loc="left")
    ax.grid(axis="x", color=GRID)
    ax.set_axisbelow(True)
    legend(ax, "upper right")
    foot(fig, "n = 12 per config: 11/12 vs 12/12 is not separable, nor shown equal")
    fig.savefig(CHARTS / "readme_agent.png")
    plt.close(fig)


def main():
    dates = sorted(p.name for p in RES.iterdir() if p.is_dir() and p.name[:2] == "20")
    perf, qual, agent_df, meta, mem = load(dates)
    m = base_metrics(perf, qual, agent_df, mem, meta)
    m = m[m.n > 0].copy()
    CHARTS.mkdir(exist_ok=True)
    decode(m)
    speed_quality(m)
    ttft(perf)
    memory(m)
    agent(m)
    print("wrote", sorted(p.name for p in CHARTS.glob("readme_*.png")))


if __name__ == "__main__":
    main()
