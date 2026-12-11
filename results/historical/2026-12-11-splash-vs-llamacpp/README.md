# Historical: Splash 1.8.0 + DFlash2 vs llama.cpp (Qwen4-35B-A3B UD-Q8_K_XL), 2026-12-11

> **Label: historical local measurement.** Recorded on this Mac on 2026-12-11 (before V2), with an earlier harness.
> Its methodology differs from V2 (see "Differences from V2"), so these numbers are **not mixed into the V2
> leaderboards**. V2 reran the baselines it compares against under identical conditions.

Mac Studio M5 Max (40-core GPU), 128 GB, macOS 27.3. One server resident at a time, sequential runs.

## Configurations

| ID | Engine | Weights | Speculation | KV | Context |
|---|---|---|---|---|---|
| A | llama-server, Unsloth build 13019 `2b6867fad` | unsloth `Qwen4-35B-A3B-GGUF` @ `baa46a43` UD-Q8_K_XL | MTP (`draft-mtp`, n_max 3, Q8_0 MTP head) | q8_0 | 1,048,576 |
| A0 | same as A | same | none | q8_0 | 1,048,576 |
| D | Splash 1.8.0 | same files | DFlash2 `incoai/Qwen4-35B-A3B-DFlash2` @ `c5a9152` | int8 | 131,072 |
| P | Splash 1.8.0 | same | same | int8 | 1,048,576 |

Splash without DFlash2 could not be run: 1.8.0 has no option to disable the draft.

## Results (medians; client-observed; `reasoning_effort: low`, T=1.0, top_p 0.95, top_k 20, 1,024 output tokens)

| Context (prompt tokens) | A: TTFT / prefill / decode | D: TTFT / prefill / decode | D draft acceptance |
|---|---|---|---|
| 4K code | 2.60 s / 1,634 / 93.2 tok/s | 0.84 s / 5,047 / 198.6 tok/s | 0.44 |
| 32K code | 19.99 s / 1,646 / 90.0 | 6.76 s / 4,871 / 141.3 | 0.29 |
| 64K code | 40.78 s / 1,611 / 106.7 | 13.82 s / 4,751 / 147.8 | 0.34 |
| 125K code | 80.79 s / 1,549 / 87.6 | 27.47 s / 4,557 / 190.2 | 0.43 |
| 4K reasoning | 2.58 s / 1,632 / 92.1 | 0.83 s / 5,096 / 172.8 | 0.35 |

A0 (no speculation): 4K 1,740 prefill / 67.5 decode; 32K 1,773 / 65.7. n = 3 cold runs per cell (A0 and P: 2).
P (1M context) matched D: 4K decode 179.7, 125K TTFT 27.3 s.

| | A (llama + MTP) | D (Splash + DFlash2) |
|---|---|---|
| Quality suite (102 graded requests) | 99/102 (coding 29/30) | 100/102 (coding 30/30) |
| Pi agent, small task (3 runs) | 3/3, 12.1–15.4 s | 3/3, 6.6–8.8 s |
| Pi agent, multi-file task (3 runs) | 3/3, 31.9 / 65.7 / 37.8 s | 3/3, 19.7 / 24.1 / 24.6 s |
| Peak system wired memory (perf sweep) | 73.6 GB + 20–27 GB compressed | 51–64 GB, ~5 GB compressed |
| Memory pressure | reached "warn" | always "normal" |

## Differences from V2 (why it is kept separate)

- Thinking was **on** (`reasoning_effort: low`) and outputs were 1,024 tokens; V2's throughput suites run with thinking
  off and 512 tokens, so every engine emits comparable token types.
- Only "code" and "reasoning" prompts; V2 adds prose, Python, C#, Rust, JSON and tool calls.
- Contexts 4K/32K/64K/125K; V2 adds 1K and 16K and runs every new configuration at a 262,144-token capacity.

## Files

- `BENCHMARK_RESULTS.json`: aggregated medians, ranges and sample counts for every cell.
- `raw/perf_*.jsonl`, `raw/reliability_*.json`, `raw/agent_*.jsonl`: per-request and per-run records.
  The quality suite used an unpublished task set: only its aggregate scores (in `BENCHMARK_RESULTS.json`) are
  published; per-item prompts and outputs are not. Agent transcripts are not published (they are kept locally); the per-run records give wall time, tool calls,
  tool errors, output tokens and hidden-test results.
- `raw/*.argv`, `raw/*.load_time`: exact launch commands (home directory replaced by `~`) and load times.
