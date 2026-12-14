# Qwen4-35B-A3B inference engines on Apple Silicon

How do local inference engines compare when serving **Qwen4-35B-A3B** on one Apple Silicon Mac? This benchmark
measures 7 engines in 21 configurations (8-bit and 4-bit weights, with and without speculative decoding) through the
OpenAI-compatible HTTP API that real clients use:
- throughput by content category, context depth, sustained generation and end-to-end latency;
- quality on a reproducible public set (132 graded items per configuration). A supplementary private set is reported
  as aggregate scores only and cannot be reproduced from this repository;
- agentic coding with Pi, graded by hidden tests;
- memory at matched context depth.

The earlier Qwen3 study (MLX-LM vs llama.cpp) lives in its own repository, [apple-silicon-llm-bench](https://github.com/BillyMRX1/apple-silicon-llm-bench), and is unchanged.

**Machine:** Mac Studio, M5 Max (40-core GPU), 128 GB, macOS 27.3. One engine resident at a time, batch size 1.
Measured 2026-12-11 → 2026-12-12.

## Results at a glance

| Question | Result (median, client-observed) |
|---|---|
| Fastest on identical Q8 weights | **Splash 1.8.0 + DFlash2**: 178.6 tok/s [125–235], 1.70× llama.cpp + MTP (105.2) |
| Fastest median decode, any weight format | **mometal + DFlash2, MLX 4-bit**: 291.0 tok/s [186–354], at 89.4% public quality vs 97.0% for the best 8-bit engines |
| Fastest agentic (Pi, 12 runs each) | **Splash on Q4_K**: 12/12 passed, 41 s. 8-bit: Splash Q8 11/12 in 64.5 s, oMLX oQ8e 12/12 in 90.4 s |
| Long prompts (longest tested ~125K) | **oMLX**: 21.5–21.8 s cold time to first token; Splash Q8 27.2 s; llama.cpp 72–82 s |
| Tokspur's advertised 390–405 tok/s | **Not reproduced under our tested conditions**: Tokspur's own timer gave a median of 185–192 tok/s here |
| Recommendation for the author's setup (single user, 8-bit weights) | **Splash 1.8.0 + incoai DFlash2 on UD-Q8_K_XL**: fastest measured on 8-bit weights, with the top public score (97.0%, shared with two others; intervals overlap) |

Reading the numbers:
- Every rate is **client-observed** and timed from the first to the last streamed token, unless it is explicitly
  labelled as an engine's internal timer. Rankings use **medians**; brackets give the slowest and fastest single
  request.
- The highest rate seen, **396.5 tok/s (mometal, 10K tokens of Python), is a single sustained run (n = 1)**. It is not
  a typical rate.
- 11/12 vs 12/12 agent passes cannot be separated with 12 runs, and the data does not show them to be equal either.
- Quality differences of a few points are within the 95% intervals (2 repetitions per item). Quality was measured
  only on speculative configurations, so the effect of speculation on quality is not isolated.
- Full answers and caveats: [`REPORT.md`](results/2026-12-12/REPORT.md).

![Decode speed by configuration](charts/readme_decode.png)

![Speed vs public quality](charts/readme_speed_quality.png)

![Cold time to first token vs prompt length](charts/readme_ttft_depth.png)

![Pi agent wall time and passes](charts/readme_agent.png)

![Memory at matched context depth](charts/readme_memory.png)

Memory figures are **system-wide** wired memory (macOS + all processes + engine), compared only between runs at the
same context depth. They are upper bounds on each engine's own footprint.

## Documents

| Document | What |
|---|---|
| [`results/2026-12-12/REPORT.md`](results/2026-12-12/REPORT.md) | findings, the Tokspur comparison, quality, agentic, memory, recommendation, failures, limitations |
| [`results/2026-12-12/LEADERBOARDS.md`](results/2026-12-12/LEADERBOARDS.md) | five leaderboards (same-weight Q8, 8-bit formats, max speed, agentic, quality-adjusted *heuristic*) plus long-context and matched-depth memory rankings |
| [`results/2026-12-12/REPORT_TABLES.md`](results/2026-12-12/REPORT_TABLES.md) | every aggregated table; CSVs in [`results/2026-12-12/summary/`](results/2026-12-12/summary/) |
| [`docs/methodology.md`](docs/methodology.md) | tracks, sampling, suites, delivered-token rule, time budgets, memory method |
| [`docs/qualification.md`](docs/qualification.md) | engine versions, weights and revisions, unsupported engines, external claims as published |
| [`REPRODUCE.md`](REPRODUCE.md) | how to rerun everything or a single configuration, and regenerate every table and chart |

Raw records are in `results/<date>/raw/*.jsonl`, one line per request, with a memory summary at the end of each file.
Incomplete runs (`raw/incomplete/`) and invalid runs with an explanation (`raw/invalid/`) are kept but not aggregated.

## Tracks

| Track | What varies | Weights |
|---|---|---|
| **A** | engine and drafter | identical unsloth **UD-Q8_K_XL** GGUF for every engine |
| **B** | engine, each in its own 8-bit-class format | oQ8e (oMLX), Prime (DankAttn), Optimized-Quality (MTPLX) |
| **X** | experimental, maximum speed, 4-bit allowed | ggml-org Q4_K GGUF, mlx-community MLX 4-bit |
| **C** | agentic coding with Pi 1.9.1 on the finalists | as served by each finalist |

## Layout

| Path | What |
|---|---|
| `configs/engines.toml` | one entry per benchmarked configuration: track, argv, health check, Pi compatibility |
| `configs/local.example.toml` | template for the git-ignored `local.toml` (model and binary paths, optional production hooks) |
| `harness/` | `session.py` (guarded engine session) · `perf.py` · `quality.py` · `agent.py` · `qualify.py` · `upstream.py` · `queue.py` (checkpointed planner) · `report.py` · `leaderboards.py` · `readme_charts.py` |
| `scripts/` | `resume.sh` (runs everything that remains, keeps the Mac awake, restores production) and the per-track runners used on 2026-12-11 |
| `tools/` | DFlash2 GGUF conversion workaround, agent-task validator, production-safety test, Pi compatibility probe |
| `tasks/` | public quality data (HumanEval, GSM8K; MIT) and the agent tasks. The private task set is never committed |
| `results/historical/` | earlier Splash vs llama.cpp results (2026-12-11), kept as recorded |
| `charts/` | README charts (`readme_*.png`) and per-track charts from `report.py` |

## Scope and limitations

- One machine (M5 Max, 128 GB), one request at a time. No concurrency, energy or thermal-throttling study.
- Prompts were tested up to ~125K tokens. Larger configured context windows were not exercised.
- Memory is system-wide wired memory, an upper bound on each engine's footprint.
- Sustained 1K/4K/10K generations are single runs.
- Engines and drafters change quickly. Results apply to the versions and revisions listed in
  [`docs/qualification.md`](docs/qualification.md).
- Vendor and community figures are quoted as published and never mixed into the measured tables.
- Full list: [`REPORT.md` → Limitations](results/2026-12-12/REPORT.md#limitations).

## License and attribution

- Code, documentation, results and charts: MIT, see [`LICENSE`](LICENSE).
- Bundled third-party data: HumanEval (© OpenAI) and GSM8K (© 2021 OpenAI), both MIT. Full notices are in
  [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
- Model weights and inference engines are **not** redistributed here. Each keeps its own license (see
  [`docs/qualification.md`](docs/qualification.md)).
- Qwen4 is a model by the Qwen team. Engine and model names belong to their owners, and no endorsement is implied.
