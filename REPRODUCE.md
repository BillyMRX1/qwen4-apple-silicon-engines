# Reproducing V2

There are two levels:
1. **Regenerate every table, leaderboard and chart from the committed raw records.** This needs no model and no Apple
   Silicon.
2. **Rerun the measurements** on your own Mac. This needs the engines and weights listed below.

## 1. Regenerate from committed raw records

```sh
python3 -m venv .venv-analysis
.venv-analysis/bin/pip install pandas matplotlib numpy
.venv-analysis/bin/python harness/report.py         # REPORT_TABLES.md, summary/*.csv, charts/v2_*.png
.venv-analysis/bin/python harness/leaderboards.py   # LEADERBOARDS.md, summary/leaderboard_*.csv
.venv-analysis/bin/python harness/readme_charts.py  # charts/readme_*.png
git status --short results charts                # the tables and CSVs should be unchanged
```

Run these from the repository root. They read `results/<date>/raw/*.jsonl`, and **nothing else in `results/`**.

Two parts of the published output cannot be regenerated from this repository:
- **Private-set quality scores.** They come from an unpublished task set kept outside Git (`private/`). Without it,
  the `private pass` columns are empty, and everything else regenerates the same. These scores are aggregate-only and
  supplementary; the public set is the reproducible quality measure.
- **`REPORT.md`.** It is written by hand from these tables. Every number in it can be traced to a table or a raw
  record.

## 2. Rerun the measurements

### Hardware and software used

| Item | Value |
|---|---|
| Machine | Mac Studio, Apple M5 Max (40-core GPU), 128 GB unified memory, AC power |
| OS | macOS 27.3; `iogpu.wired_limit_mb` 114688 (left at that value, not tuned for this study) |
| Python | 3.11+ for measurement: the standard library plus the `tokenizers` package, which re-counts delivered tokens and builds the depth prompts from `TOKENIZER_JSON`. Analysis needs pandas and matplotlib in a separate venv |
| Agent | Pi 1.9.1 |
| Engines | versions and commits per engine in [`docs/qualification.md`](docs/qualification.md) ("Matrix") |
| Machine record | [`results/2026-12-11/machine.json`](results/2026-12-11/machine.json) |

### Weights (Hugging Face repository @ revision)

| Track | Weights |
|---|---|
| A | `unsloth/Qwen4-35B-A3B-GGUF` @ `baa46a43`, UD-Q8_K_XL (2 shards); Q8_0 MTP head for llama.cpp; drafters `incoai/Qwen4-35B-A3B-DFlash2` @ `c5a9152` and `RadixArk/Qwen4-35B-A3B-Dflash2` @ `162f0a55` |
| B | `mlx-community/Qwen4-35B-A3B-oQ8e-mtp` @ `a6ecad02` · `Dankpaws/Qwen4-35B-A3B-DankAttn-Prime` @ `5c633316` · `Youssofal/Qwen4-35B-A3B-MTPLX-Optimized-Quality` @ `2cf058a4` |
| X | `ggml-org/Qwen4-35B-A3B-GGUF` Q4_K @ `a13293c9` · `san-digital/Qwen4-35B-A3B-tokspur-DFlash2` @ `61ca6a6f` · `mlx-community/Qwen4-35B-A3B-4bit` @ `8f55c017` |

The unsloth repository has since moved on (to `3260a77d`). Pin the revision above to get the same files. The
harness never downloads anything: you point it at files you already have.

Llama.cpp needs the DFlash2 drafters converted to GGUF. Use `tools/convert_dflash2_qwen4.py`; the reason is
explained in that file.

### Configure

```sh
cp configs/local.example.toml configs/local.toml   # git-ignored: fill in model and binary paths
```

`[production]` is optional. Use it only if a production model server runs on the same Mac and must be stopped
around each experiment. With it empty, nothing is stopped or restored.

### Run one configuration

Configuration names are the `[name]` tables in `configs/engines.toml`, for example `splash-incoai`.

```sh
python3 harness/session.py splash-incoai --perf "--suite decode,depth --reps 3"
```

The engine is started, measured and stopped, and its raw file lands in `results/<today>/raw/`. Other workloads use
the same session wrapper:

```sh
python3 harness/session.py CONFIG --cmd "python3 harness/quality.py CONFIG --sets public --reps 2"
python3 harness/session.py CONFIG --cmd "python3 harness/agent.py CONFIG --reps 3"
```

`--cmd` can be repeated. A later command still runs if an earlier one fails. `--no-production` skips the
stop/restore hooks.

### Run everything that remains

```sh
python3 harness/queue.py status   # planned jobs, done jobs and attempts left (from the raw files)
BENCH_PY=/path/to/measurement/venv/bin/python scripts/resume.sh
                                     # runs every remaining job detached; keeps the Mac awake; restores production
```

The queue treats a raw file as complete only when its last line is the memory summary. A job that fails is retried
at most 3 times, and its partial file is kept.

## Rules that affect the numbers

These are applied automatically. Details are in [`docs/methodology.md`](docs/methodology.md).
- **Delivered tokens.** Rates are computed from tokens the client actually received. A record where the client
  received less than 40% of the reported tokens is flagged, and its rate is recomputed.
- **Depth time budget.** A context level is skipped when its projected cold time to first token exceeds 600 s, and
  run once when it exceeds 180 s. Skipped levels are recorded as such.
- **Memory.** System-wide wired memory, compared only between runs of the same suite.
- **Pi and Tokspur.** Pi needs `compat.supportsStore: false` for Tokspur 0.8.0. It is set per engine in
  `engines.toml` (`pi_compat`).
