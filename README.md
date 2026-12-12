# V2: Qwen4-35B-A3B serving engines on Apple Silicon

V2 benchmarks Qwen4-35B-A3B serving engines through the OpenAI-compatible HTTP API that real clients use:
- throughput by content category, context depth, sustained generation and end-to-end latency;
- quality: a public set plus a private set, of which only aggregate scores are published;
- Pi agentic coding graded by hidden tests;
- memory.

V1 (repository root) is unchanged.

- **Report (2026-12-12):** [`results/2026-12-12/REPORT.md`](results/2026-12-12/REPORT.md)
- **Leaderboards:** [`results/2026-12-12/LEADERBOARDS.md`](results/2026-12-12/LEADERBOARDS.md)
  - Five leaderboards: same-weight Q8, high-precision formats, max speed, agentic, quality-adjusted.
  - Extra rankings: long context, and memory at matched context depth (short prompts; cold prompts to ~125K).
- **All tables:** [`results/2026-12-12/REPORT_TABLES.md`](results/2026-12-12/REPORT_TABLES.md); CSVs in `summary/`; charts in [`charts/`](charts/)
- **Methodology:** [`docs/methodology.md`](docs/methodology.md)
- **Engine qualification and external claims:** [`docs/qualification.md`](docs/qualification.md)
- **Raw records:** `results/<date>/raw/*.jsonl`, one line per request.
  - Incomplete runs are in `raw/incomplete/` and invalid runs, with explanations, in `raw/invalid/`. Neither is aggregated.

## Layout

| Path | What |
|---|---|
| `configs/engines.toml` | one entry per benchmarked configuration: track, argv, health check, Pi compatibility |
| `configs/local.example.toml` | template for the git-ignored `local.toml` (model and binary paths, production hooks) |
| `harness/` | `session.py` (guarded engine session) · `perf.py` · `quality.py` · `agent.py` · `qualify.py` · `upstream.py` · `queue.py` (checkpointed planner) · `report.py` · `leaderboards.py` |
| `scripts/resume.sh` | resumes all remaining experiments from the last complete raw file, keeping the Mac awake (`caffeinate`) and restoring production at the end |
| `tools/` | DFlash2 GGUF conversion workaround, agent-task validator, production-safety test, Pi compatibility probe |
| `tasks/` | public quality data (HumanEval, GSM8K; MIT) and agent tasks. The private task set is never committed |

## Reproduce

```sh
cp v2/configs/local.example.toml v2/configs/local.toml   # fill in paths
python v2/harness/queue.py status                         # what is done / still to run
v2/scripts/resume.sh                                      # run everything that remains (detached)
.venv-analysis/bin/python v2/harness/report.py && .venv-analysis/bin/python v2/harness/leaderboards.py
```
