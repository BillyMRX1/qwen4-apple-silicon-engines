# Qwen4-35B-A3B inference engines on Apple Silicon: V2 report (2026-12-11 → 2026-12-12)

Machine: Mac Studio, **M5 Max** (40-core GPU), 128 GB, macOS 27.3, `iogpu.wired_limit_mb` 114688, AC power
(`results/2026-12-11/machine.json`). One engine resident at a time, batch size 1.

Every number below comes from raw records in `results/2026-12-11/raw` and `results/2026-12-12/raw`, except the
private-set quality scores, whose per-item records are not published (see "Quality"). The full tables
are in [`REPORT_TABLES.md`](REPORT_TABLES.md) and the five leaderboards are in [`LEADERBOARDS.md`](LEADERBOARDS.md).
Cells read **median [min–max] (n)**. "Decode" is the client-observed rate from the first to the last streamed token,
computed from **delivered** tokens. It uses T 1.0, top_p 0.95, top_k 20, thinking off, and 512 tokens across 7
content categories × 3 repetitions (n = 21). Methodology: [`../../docs/methodology.md`](../../docs/methodology.md).

Labels used for results:
- **local**: measured here.
- **external claim**: a vendor or community figure, never mixed into the tables.
- **failed / unsupported**: the engine could not run the test.
- **skipped**: deliberately not run, with the stated reason.

## Throughput terms used in this report

| Term | Meaning |
|---|---|
| **median** | the middle value over n requests; all rankings use medians |
| **[min–max]** | the slowest and fastest **single request** in that set |
| **peak / best** | the single fastest request or burst observed: an upper extreme, never a typical rate |
| **client-observed** | timed by the benchmark client from the first to the last streamed token, from tokens actually received. **Every table and leaderboard uses this unless a row says otherwise** |
| **engine internal timer** | the engine's own measurement (Tokspur `request_timing.generation_us`, llama.cpp `timings`). Used only in the Tokspur comparison, where the vendor's claim is defined that way; labelled in each row |
| **sustained** | one long generation (1K, 4K or 10K output tokens), **n = 1 per cell**, client-observed |
| **decode** | generation speed after the first token; it excludes prompt processing (see TTFT) |

## Answers

| Question | Answer | Evidence |
|---|---|---|
| 1. Fastest on identical Q8 weights | **Splash 1.8.0 + incoai DFlash2**: 178.6 [125–235] tok/s. The RadixArk drafter ties at 177.0 (within spread). llama.cpp + MTP: 105.2 | Track A, n = 21 each |
| 2. Fastest unrestricted (any format) | **mometal + DFlash2 on MLX 4-bit**: median 291.0 [186–354] tok/s, then Splash on Q4_K at 250.3 [163–328] and oMLX on MLX 4-bit at 227.4. All three trade quality (below) | Track X, client-observed, n = 21 each |
| 3. Fastest agentic (Pi, hidden tests) | **Splash on Q4_K**: 12/12 passed, 41 s total (sum of the median wall time per task). Among 8-bit configurations Splash Q8 was fastest (64.5 s) but passed 11/12; oMLX oQ8e passed 12/12 in 90.4 s. With 12 runs each, this study cannot tell whether that one failure reflects a real reliability difference; see "Agentic results" | Track C, 4 tasks × 3 reps |
| 4. Long context (longest tested prompt, ~125K tokens) | **oMLX** (oQ8e or MLX 4-bit): 21.5–21.8 s cold TTFT. MTPLX 22.5 s, Splash Q8 27.2 s, DankAttn 31.6 s, llama.cpp 74.9–82.0 s, Tokspur 143 s. Splash keeps the fastest decode at depth among 8-bit engines (191 tok/s) | depth suite, 3 cold reps |
| 5. Memory efficiency (matched depth) | **mometal MLX 4-bit**: 8.5 tok/s per GB at short prompts (34.2 GB), then Splash Q4_K at 7.7 (32.6 GB). Splash Q8: 48.8 GB at short prompts, 57.0 GB at 125K | peak **system-wide** wired memory, 1 Hz, compared only within the same suite; see "Memory" |
| 6. Recommended backend for this setup | **Splash 1.8.0 + incoai DFlash2 on UD-Q8_K_XL** (the author's existing production server; no change) | see "Recommendation for this setup" |
| Does Tokspur's advertised 390–405 tok/s reproduce? | **Not under our tested conditions.** Tokspur's own timer gave a median of 185–192 tok/s here. Rates near 400 tok/s did occur on this Mac, but only for other engines, on 4-bit weights and predictable code, and the highest was a single run | see "Tokspur's advertised 390–405 tok/s" |

## Tokspur's advertised 390–405 tok/s

**The claim (external, as published by the vendor).** Tokspur reports 404.97 tok/s (98K draft vocabulary) and 392.42 tok/s (full vocabulary).
- Conditions: Q4_K weights on a MacBook Pro M5 Max, timed by the engine's native timer (first to last token, prefill excluded).
- Workload: six undisclosed prompts, about 278 token intervals in total.
- Also claimed: "9.1×" over its own direct mode (43.30 tok/s) and 344 tok/s over HTTP.

**Measured here (local).** The test used the same chip class (M5 Max, 40-core GPU) in a Mac Studio rather than a
MacBook Pro, the same `ggml-org` Q4_K file and Tokspur 0.8.0. The vendor's six prompts are not published, so its exact
workload could only be approximated.

| Condition (timer; statistic) | Tokspur `speed` preset | Tokspur DFlash2 preset | Splash on the same Q4_K file |
|---|---|---|---|
| Vendor-style: 6 short greedy 48-token bursts (**engine internal timer**; median, peak) | median **191.5**, peak 228 | median **185.1**, peak 247 | (Splash has no comparable internal timer) |
| Same bursts (**client-observed**; median, peak). Short bursts over-read on the client because tokens arrive in packets of 40–64, so first-to-last spans only part of the generation | median 236, peak 305 | median 266, peak 379 | median 343, peak 383 |
| Vendor-style cached 2,079-token Rust prompt, 256 tokens (client-observed; median of 3) | 198 | 192 | 274 |
| Standardised decode, 7 categories (client-observed; median [min–max], n = 20–21) | 166.4 [22–223] | 152.9 [104–227] | 250.3 [163–328] |
| Sustained 1K / 4K / 10K, Python (client-observed; **n = 1 each**) | 199 / 224 / 237 | (not run) | 318 / 314 / 342 |
| Sustained 1K / 4K / 10K, prose (client-observed; **n = 1 each**) | 112 / 122 / 114 | (not run) | 163 / 170 / 172 |
| Decode at ~125K context (client-observed; median of 3 cold) | 184 | 191 | 278 |
| Cold TTFT at ~125K (median of 3 cold) | 143 s (prefill ~880 tok/s) | 143 s | 25.6 s |
| Public quality (132 items) | 92.4% | (not run) | 90.9% |
| Pi agentic (4 tasks × 3), sum of median task wall times | 12/12, 89.3 s (only with Pi's `supportsStore: false`) | (not run) | 12/12, 41.0 s |

Findings:
- **The advertised figure was not reproduced under our tested conditions.** Using Tokspur's own internal timer and
  the vendor's measurement style, the median was 185–192 tok/s and the fastest single burst 247 tok/s, about half the
  advertised value.
- **This does not show the published result is wrong.** The vendor's prompts are undisclosed, its machine is a
  MacBook Pro, and its build, temperature and draft settings may differ. A different prompt set alone can move
  speculative decoding speed a lot: see the spread between prose and Python here.
- **Its direct mode is close to the vendor's figure** (40.5 here vs 43.3 published), so the "9.1×" ratio is measured
  against a slow baseline. llama.cpp decodes the same Q4_K file at 86.6 tok/s without any speculation, twice Tokspur's direct mode.
- **Speeds near 400 tok/s did occur on this Mac, from other engines:**
  - mometal reached **396.5 tok/s over 10,240 tokens of Python**. This was a **single sustained run (n = 1)**,
    client-observed and not repeated, so it is one observation, not a typical or reproducible rate. Its other
    sustained single runs were 361 (Python, 1K and 4K) and 198–224 (prose).
  - Splash on Q4_K reached a peak of 383 tok/s on one 48-token client-timed burst, and 342 tok/s in a single 10K-token
    Python run.
  - Both used 4-bit weights, a single request and highly predictable text. No engine came near 390 on the
    standardised 7-category median (the best was mometal at 291).
- **Agentic use:** Tokspur 0.8.0 does not serve Pi with Pi's default settings. Version 0.8.0 rejects the OpenAI `store` field with HTTP 400
  ("invalid chat request"); see "Negative findings". With Pi's documented `supportsStore: false` setting it passes 12/12. Its total of 89.3 s
  is more than twice Splash's 41.0 s on the same Q4_K file. Slow prefill dominates the 76K-token retrieval task
  (median 46 s vs 12.6 s).
- **Distribution preservation is not proven** for any engine (next section). Tokspur's speed and DFlash2 presets
  produce identical greedy text to each other on 7/7 prompts. Both differ from Tokspur direct mode on 7/7, from about
  the 120th character.

## Distribution preservation vs greedy agreement

Greedy agreement means the same text for the same prompt at T 0. It is **evidence, not proof**, that speculation
leaves the output distribution unchanged.
- Batched verification uses different kernel shapes, which can flip near-ties.
- So disagreement is not proof of a change either.

| Comparison (same weights) | Identical greedy outputs |
|---|---|
| llama.cpp Q8, MTP vs no speculation | 0–1/7 (flips at token 44–403) |
| llama.cpp Q4_K, MTP vs no speculation | 1/7 |
| Three llama.cpp DFlash2 variants (incoai, incoai probabilistic, RadixArk) | identical to each other |
| Tokspur speed vs Tokspur DFlash2 | 7/7 |
| Tokspur speed or DFlash2 vs Tokspur direct | 0/7 |
| Splash vs llama.cpp (any pairing, Q8 or Q4_K) | 0/7, first difference at about character 75 (median) |

What the data supports:
- The quality suite is the measurable check on output quality, but **it does not isolate the effect of
  speculation**: quality was run only on speculative configurations, with no non-speculative baseline on the same
  weights. What it shows is that the speculative 8-bit configurations reach the top public score observed here:
  - llama.cpp + MTP: 97.0% public.
  - Splash + DFlash2: 97.0% public.
  - oMLX + DFlash2: 97.0% public.
- A proof of distribution preservation would need sampled-token statistics (for example, KL divergence against a
  non-speculative reference). V2 does not provide that, and no result here should be read as one.

## Agentic results

Pi 1.9.1 runs 4 coding tasks × 3 repetitions per configuration (n = 12). Each run is graded by hidden tests the agent
cannot see. Full table: `LEADERBOARDS.md` → Agentic.

- **12/12:** Splash Q4_K, Tokspur speed, oMLX oQ8e, DankAttn, mometal, MTPLX, llama.cpp + MTP (Q8).
- **11/12:** Splash Q8, llama.cpp + MTP (Q4_K), oMLX MLX 4-bit.

The three failed runs:

| Config | Task, repetition | What failed |
|---|---|---|
| splash-incoai (Q8) | medium, rep 0 | visible tests passed; one hidden edge case failed (`test_h_fx_round_negative`, rounding of negative amounts) |
| llama-up-q4k-mtp | medium, rep 1 | the same hidden edge case |
| omlx-mlx4-dflash2 | medium, rep 1 | the agent hit the output limit (33K tokens) and the visible tests did not pass |

What this supports:
- The two edge-case failures are model solutions that missed a hidden requirement. Neither run shows signs of an
  engine fault (no tool errors, no truncation).
- **11/12 and 12/12 are not statistically distinguishable at n = 12** (Fisher exact p = 1.0; Wilson 95% intervals
  64.6–98.5% and 75.7–100%).
- **That is not evidence that they are equally reliable.** Ruling out a gap of even 10 percentage points would need
  far more runs. The pass counts are reported as observed, and wall time is compared only as measured.

## Quality

Sample sizes:
- **Public set:** 132 graded items per engine (66 tasks × 2 repetitions), T 1.0, reasoning low.
- **Private set:** 90 items. The tasks are unpublished. Only aggregate pass rates are reported, so these scores
  **cannot be reproduced or audited from this repository**. Treat them as supplementary; every conclusion here rests
  on the public set.

Wilson 95% intervals:

| Config | Weights | Public (reproducible) | 95% CI | Private (aggregate only) | 95% CI |
|---|---|---|---|---|---|
| splash-incoai | UD-Q8_K_XL | 97.0% | 92.5–98.8 | 98.9% | 94.0–99.8 |
| omlx-oq8e-dflash2 | oQ8e | 97.0% | 92.5–98.8 | 96.7% | 90.7–98.9 |
| llama-up-mtp | UD-Q8_K_XL | 97.0% | 92.5–98.8 | 97.8% | 92.3–99.4 |
| llama-up-q4k-mtp | Q4_K | 96.2% | 91.4–98.4 | 95.6% | 89.1–98.3 |
| mtplx-oq | MTPLX OQ (8-bit) | 93.2% | 87.5–96.4 | 97.8% | 92.3–99.4 |
| tokspur-q4k-speed | Q4_K | 92.4% | 86.6–95.8 | 96.7% | 90.7–98.9 |
| dankattn-prime | Prime (8-bit) | 90.9% | 84.8–94.7 | 98.9% | 94.0–99.8 |
| splash-q4k-incoai | Q4_K | 90.9% | 84.8–94.7 | 97.8% | 92.3–99.4 |
| mometal-mlx4-dflash2 | MLX 4-bit | 89.4% | 83.0–93.6 | 94.4% | 87.6–97.6 |
| omlx-mlx4-dflash2 | MLX 4-bit | 88.6% | 82.1–93.0 | 94.4% | 87.6–97.6 |

Notes:
- **Where the public losses are.** Instruction-format checks show the largest gap: the 8-bit Splash, oMLX and MTPLX
  configurations score 12/12, while the 4-bit engines score 6–10/12 (mometal 6, oMLX MLX 4-bit 7, Splash Q4_K and Tokspur 8, llama.cpp Q4_K 10) and DankAttn 8/12. HumanEval is next: 33–38/40.
  GSM8K is 37–40/40 everywhere.
- **Same Q4_K file, different results.** llama.cpp scored 127/132 and Splash 120/132. The gap comes from HumanEval
  (38 vs 33) and instruction checks (10 vs 8). With n = 2 repetitions at T 1.0 this is suggestive, not established;
  the intervals overlap.
- **Quality-adjusted score.** `LEADERBOARDS.md` ranks decode × public pass rate. This is an **experimental
  heuristic**, not a validated measure of intelligence, usefulness or productivity. It ignores latency, agent results
  and the confidence intervals, and it treats a pass-rate gap as a proportional slowdown, which nothing here
  establishes.
- **Loop flags.** The loop detector flags 1–5 items per engine. Most flags are long Python outputs (repetitive test
  code), not degenerate loops.

## Recommendation for this setup

The author runs a single-user Qwen4 server on this Mac and requires 8-bit weights. For that use, the recommendation is
to **keep Splash 1.8.0 + incoai DFlash2 on UD-Q8_K_XL with int8 KV**, the configuration already in use. Other
priorities (more speed, less memory, 4-bit weights, many concurrent users) could lead to a different choice. Why:
- Fastest engine measured on these weights: median 178.6 tok/s, 1.70× llama.cpp + MTP.
- Top public quality score observed (97.0%, shared with oMLX oQ8e and llama.cpp + MTP). Its 95% interval overlaps
  those of most other engines, so this is not a demonstrated quality advantage.
- Configured for a 1,048,576-token context window (`--max-context 1048576`). This study **tested prompts only up to
  ~125K tokens**, so quality, speed and memory beyond that are untested here.
- Already integrated with the author's existing tools, and needs no new weights.
- At 125K it is 5 s behind oMLX on time to first token (27.2 vs 21.8 s), but decodes faster at depth (191 vs 150 tok/s).

Alternatives, and why they do not replace it:
- **oMLX oQ8e + DFlash2.**
  - For: the same public score (97.0%), faster prefill, and 12/12 agentic (vs Splash Q8's 11/12, a difference this study cannot
    resolve).
  - Against: 4.9% slower median decode (a small gap relative to the per-request spread), more memory (67.5 vs 48.8 GB at short prompts, 75.1 vs 57.0 GB at 125K, system-wide
    wired), a different weight file and a Python runtime stack.
  - Verdict: the credible second choice.
- **Splash on Q4_K.**
  - For: +40% decode, 12/12 agentic, fastest agent wall time, 32.6 GB wired at short prompts (41.5 GB at 125K).
  - Against: public score 6.1 points lower (90.9% vs 97.0%). The 95% intervals overlap, so the size of the gap is
    uncertain.
  - Verdict: a candidate only if speed outranks quality. The author's preference for 8-bit weights stands.
- **Engines not suited to replace it on this Mac, for the reasons stated:**
  - mometal: single lane, 4-bit only.
  - Tokspur 0.8.0: Q4_K/Q5_K only, slow prefill, rejects the OpenAI `store` field, and dropped truncated tool calls in
    3 decode runs.
  - uzu: does not start with local files.
  - DankAttn: its documentation calls M5 Max "untested". It ran correctly here, but scored 90.9% public.

## Negative findings and failures (all recorded in raw data)

- **Tokspur 0.8.0 and Pi.** Tokspur rejects any request containing `store` (HTTP 400 "invalid chat request").
  - Pi sends `store: false` by default. Isolated by `tools/probe_pi_compat.py`: removing `store` alone gives 200;
    tools, `reasoning_effort` and `max_completion_tokens` are all accepted.
  - The 3 queued attempts failed. The run was repeated with Pi's `supportsStore: false`, set for Tokspur configurations
    only: 12/12 passed.
- **Tokspur tool calls not delivered.** In 3 tool-call decode runs, Tokspur counted 512 tokens but delivered 41–80.
  - The truncated tool call was dropped, which made a naive rate look like 1,039 tok/s.
  - Rates are now computed from delivered tokens. These records are flagged `undelivered_tokens`.
- **uzu 0.7.13 (Mirai-M)** fails at start-up ("can not get encoding config") on all 3 attempts.
  - It appears to need Mirai's own catalog or SDK service rather than a plain local folder.
  - Loading by repository ID could trigger a second ~31 GB download. That was not attempted without approval.
  - Status: **failed**.
- **Tokspur direct mode depth** is bounded by the time-budget rule. Prefill runs at about 40 tok/s (431 s cold TTFT at
  16K), so 32K–125K were **skipped** (projected 860–3,281 s per request). The skipped points are recorded as
  `skipped (time budget)` records.
- **Tokspur direct, 7 errors (2026-12-11).** These are `connection refused` records from the planned pause: the engine
  was shut down while a decode run was in flight. They are not engine faults; the run was completed on 2026-12-12.
- **The first Pi run on Splash (2026-12-12) was invalid.** Pi 1.9.1 reads an environment-variable API key only as
  `$NAME`, so all 12 runs got HTTP 401.
  - The run was repeated after the fix. The invalid file is kept in `raw/invalid/` with an explanation.
  - `agent.py` now aborts when Pi gets no model response, instead of recording failures.
- **Unsupported or out of scope:**
  - Kapitsa 0.2.45: rejects `qwen4exp`.
  - Strata: Qwen4 runs on CUDA/HIP only.
  - Gufo: AMD only.
  - Quasar: no public engine found.
  - Warpgrid: not prioritised (its own M5 Max figure is 78.7 tok/s in its "lossless" mode).
  - Details: [`../../docs/qualification.md`](../../docs/qualification.md).
- **Track A llama.cpp DFlash2** is slower than llama.cpp + MTP: 75–77 vs 105 tok/s, acceptance 0.22–0.24 vs 0.69.

## Memory

What is measured:
- **Peak wired memory for the whole machine** (`vm_stat`, sampled at 1 Hz): macOS, every other process and the
  engine together.
- The baseline from other processes is **not subtracted**, so every figure is an upper bound on the engine's own
  footprint.
- Each raw file runs one suite, and peaks are compared only between runs of the same suite, i.e. the same context
  depth.

| Config | Weights | Short prompts (decode suite, ≤1.2K) | Cold prompts to ~125K (depth suite) | Growth |
|---|---|---|---|---|
| splash-q4k-incoai | Q4_K | 32.6 GB | 41.5 GB | +8.9 |
| llama-up-q4k-mtp | Q4_K | 35.8 | 35.8 | 0.0 |
| tokspur-q4k-speed | Q4_K | 34.4 | 34.4 | 0.0 |
| mometal-mlx4-dflash2 | MLX 4-bit | 34.2 | 36.9 | +2.7 |
| omlx-mlx4-dflash2 | MLX 4-bit | 41.6 | 49.0 | +7.4 |
| **splash-incoai (recommended)** | UD-Q8_K_XL | **48.8** | **57.0** | +8.2 |
| llama-up-mtp | UD-Q8_K_XL | 54.2 | 54.2 | 0.0 |
| dankattn-prime | Prime (8-bit) | 56.9 | 58.2 | +1.2 |
| mtplx-oq | MTPLX OQ (8-bit) | 53.4 | 82.7 | +29.3 |
| omlx-oq8e-dflash2 | oQ8e | 67.5 | 75.1 | +7.6 |

How to read it:
- llama.cpp and Tokspur allocate the KV cache for their configured context at start-up, so they barely grow with the
  prompt. The other engines grow as the prompt grows.
- **An earlier draft of this report gave Splash Q8 64.4 GB.** That peak came from the finalist-only end-to-end suite,
  where Splash's prefix cache keeps earlier prompts. It is not comparable to engines that did not run that suite, and it
  has been replaced by the matched figures above.
- Peaks from the longgen and e2e suites stay in `REPORT_TABLES.md` (memory table, `suite` column) and are not ranked.
- No configuration swapped out in any run.

## Changes made during the run (methodology)

1. **Rates from delivered tokens.** `report.py` replaces `usage`-based rates when fewer than 40% of the reported tokens
   reach the client. The reported value is kept in `*_reported`.
2. **Bounded depth runtime.** A depth level whose projected cold TTFT exceeds 600 s is skipped. Above 180 s, a level
   gets a single cold request. Only Tokspur direct mode triggered either rule.
3. **Pi profile.** The API key is passed as `$BENCH_V2_KEY` (Pi ≥ 1.9). Per-engine `pi_compat` was added (Tokspur:
   `supportsStore: false`).
4. **Greedy agreement** is now reported for Track X as well as Track A.

## Limitations

- One machine and batch size 1. Energy is not measured (only uzu reports it, and uzu did not run).
- Quality uses 2 repetitions per item and agentic tasks 3. Differences of a few percentage points are within noise;
  see the intervals.
- Sustained generation (1K/4K/10K) has n = 1 per cell; the 396.5 tok/s mometal figure is one such cell.
- Context: the longest prompt tested is ~125K tokens. Configured capacities (Splash 1,048,576 tokens; the others as set
  in `configs/engines.toml`) were not exercised beyond that.
- Agentic: 12 runs per configuration. 11/12 vs 12/12 is not statistically distinguishable (Fisher exact p = 1.0), and
  that is not evidence that the configurations are equally reliable.
- The quality-adjusted ranking is an experimental heuristic (see "Quality").
- Speed differences of a few percent were not tested for significance. Decode medians pool 7 content categories, and
  per-request rates span a wide range (e.g. Splash Q8 125–235, oMLX oQ8e 130–197 tok/s). So gaps like 178.6 vs 169.9
  tok/s are small relative to that spread.
- Quality was measured only on speculative configurations; the effect of speculation on quality is not isolated.
- Private-set quality scores are aggregate-only and cannot be reproduced or audited from this repository. All
  conclusions rest on the public set.
- "Peak wired" is system-wide wired memory: an upper bound on the engine's own footprint. It is compared only at
  matched depth (see "Memory").
- The Splash results use int8 KV, as in the author's server. The bf16 KV variant is within 3% on decode.
- DankAttn: all served weight hashes match the publisher's Hugging Face LFS hashes
  (`qualification/dankattn-prime-hashes.json`). Its served model id `qwen38-flash-next` is a naming fallback in its
  server code, not a different model: the manifest gives `qwen4_moe`, 40 layers, hidden size 2048, 256 experts with 8 active.
