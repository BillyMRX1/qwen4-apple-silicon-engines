# V2 methodology: Qwen4-35B-A3B inference engines on Apple Silicon

V1 ([apple-silicon-llm-bench](https://github.com/BillyMRX1/apple-silicon-llm-bench)) compared MLX-LM and llama.cpp on Qwen3 with each project's synthetic benchmark tool.
V2 compares *serving engines* on Qwen4-35B-A3B through the same OpenAI-compatible HTTP API that real clients use,
and adds quality, agentic coding and memory measurements. V1's results and code are unchanged and stay in that repository.

## Tracks (never ranked together)

| Track | What is held constant | What may differ | Question it answers |
|---|---|---|---|
| **A: same-weight Q8** | target weights: `unsloth/Qwen4-35B-A3B-GGUF` UD-Q8_K_XL (sha256 per shard in the run metadata), tokenizer, chat template, prompts, sampling, output length, context depth | engine, speculative method and draft, KV precision | Which *runtime* is fastest on identical weights? |
| **B: 8-bit-class engine formats** | 8-bit-class quantization, same prompts and sampling | weight format (MLX affine 8-bit, DankAttn Prime, MTPLX pack), engine, drafter | How do other high-precision engines compare? |
| **X: maximum experimental speed** | prompts and sampling | quantization (4-bit class), format, engine, drafter, engine-specific speed presets | What is the fastest Qwen4 on this Mac, and what does it cost in quality? |
| **C: agentic coding** | Pi version, Pi profile (only base URL/model id differ), task instructions, tools, thinking level, hidden tests | engine configuration | Does speed translate into faster *correct* task completion? |

Within Track X, configurations that load the **same file** (ggml-org `Q4_K`, used by Tokspur, Splash and llama.cpp)
form a same-weight Q4 group. Different 4-bit formats (MLX affine 4-bit g64, Mirai-M, …) are different weights and
are never described as identical.

## Throughput workloads (`harness/perf.py`)

- **Decode by content category:** prose, Python, C#, Rust, JSON, multi-step reasoning, tool-call generation.
  About 1K prompt tokens (system preamble + task), 512 output tokens, **thinking off**
  (`reasoning_effort: none` + `chat_template_kwargs.enable_thinking: false`) so every engine emits the same kind of
  tokens. Speculative decoding speed depends strongly on how predictable the text is, so categories are reported
  separately and never averaged into one headline without the spread.
- **Context depth:** one coding request on real public source code (llama.cpp at a pinned commit) at 1K, 4K, 16K, 32K,
  64K and 125K prompt tokens (exact counts with the Qwen4 tokenizer). **Cold** = unique prefix (nothing cached);
  **warm** = the identical prompt resent (prefix-cache hit).
- **Sampling:** `sampled` = T 1.0, top_p 0.95, top_k 20 (same as the historical runs); `greedy` = T 0 (used for
  exactness checks and as an upper bound on draft acceptance).
- Repetitions: decode 3 reps per category (n = 21 per configuration), greedy 1 rep, depth 3 cold + 2 warm.
  Every table reports **median [min–max] (n)**.

## Rates are never interchangeable

| Name | Measured by | Includes |
|---|---|---|
| `client_ttft_s` | this client | HTTP, queueing, prompt processing, first token |
| `client_decode_tok_s` | this client, first to last streamed delta | decode, verification, HTTP streaming; excludes prefill |
| `client_e2e_tok_s` | this client, completion tokens / whole request | everything |
| `client_prefill_tok_s` | uncached prompt tokens / TTFT | approximate (TTFT also contains the first decode step) |
| `server_*` | the engine (`timings`, Prometheus counters) | whatever the engine defines; recorded verbatim |
| native | engine-internal timers with no HTTP (e.g. Tokspur `--telemetry-stdout`) | reported only in the "upstream conditions" sections |

Token counts come from the server's `usage`; every record also re-counts the generated text with the Qwen4 tokenizer
(`local_completion_tokens`) to catch engines that misreport. **Rates are computed from delivered tokens:** when fewer
than 40% of the reported tokens reach the client (honest engines deliver at least 54%, even on tool calls, whose
markup tokens are not re-counted), the record is flagged `undelivered_tokens`. Its decode and e2e rates are recomputed
from delivered tokens over the post-first-token time, and the reported values are kept in `*_reported`. A tool-call
prompt answered without any tool call is counted separately.

**Bounded runtime.** A depth level whose projected cold TTFT (from the previous level, assumed linear) exceeds 600 s
is skipped, along with every deeper level. A level whose first cold request takes over 180 s gets n = 1 and no warm
repeats. Each skip is written as its own record (`error: "skipped (time budget): …"`) and reported separately from
errors.

## Speculative decoding

Recorded per request where the engine exposes it: drafted and accepted tokens (acceptance = accepted / drafted),
verification rounds and accepted tokens per round (llama.cpp per-position counters). Distribution preservation is
checked two ways: (1) greedy text identity against the same weights without speculation (where an engine can disable
it), and (2) quality-suite scores. Different numerics (KV precision, kernels) can legitimately change greedy text;
mismatches are reported, not hidden. Greedy agreement is evidence, not proof: batched verification uses different
kernel shapes than single-token decode, which can flip near-ties, so disagreement does not prove a change either.
V2 does not measure sampled-token statistics (e.g. KL divergence against a non-speculative reference) and therefore
makes no claim of proven distribution preservation for any engine.

## Quality (`harness/quality.py`)

- **public set** (reproducible): 20 HumanEval problems (unit tests), 20 GSM8K problems (exact answer), 4 multi-file
  repository questions, 3 instruction-format checks, 2 multi-tool calls, 6 Indonesian/Japanese/English tasks,
  needles at 32K and 120K tokens. All at `reasoning_effort: low`, T 1.0. Every output is scanned for loops.
- **private set** (supplementary): the author's unpublished task set, which reproduces the historical 102-request
  suite. Only aggregate pass rates are published, so these scores cannot be reproduced or audited from this
  repository. Every conclusion rests on the public set.

## Agentic coding (`harness/agent.py`, Track C)

Pi with tools read, bash, edit, write, grep, find, ls; thinking `low`; disposable workspaces; hidden tests applied
afterwards with the original test files restored (tampering detected). Tasks: `small` (single-file implementation +
bugs), `medium` (multi-file), `diagnose` (root-cause repair + written diagnosis), `retrieval` (two turns in one
session over a ~76K-token repository). Recorded: correctness, wall time per turn, tool calls, tool errors, invalid
calls, retries, output tokens, max context.

The Pi profile is identical for every engine except base URL, model id and, where an engine rejects a standard
OpenAI field, a documented Pi compatibility switch set in `configs/engines.toml` (`pi_compat`; only Tokspur, which
rejects `store`). If Pi gets no model response at all (authentication, connection or request rejection), `agent.py`
aborts instead of recording a failed task, and the job is retried.

## Memory, energy and machine state

1 Hz sampling of system wired / compressed memory, swap counters, memory pressure, GPU utilisation and server
RSS/CPU during every run. Energy is reported only where an engine measures it itself (uzu `--measure-energy`).
`results/<date>/machine.json` records chip, cores, memory, macOS, power source and thermal state.

Memory comparisons:
- **Wired memory is system-wide**: macOS, every other process and the engine together. The baseline from other
  processes is not subtracted, so a peak is an upper bound on the engine's own footprint.
- **Peaks are compared only at matched context depth.** Each raw file runs one suite, and its memory record covers
  that suite alone. The leaderboards rank memory twice:
  - the decode suite (prompts of at most ~1.2K tokens), which every configuration ran;
  - the depth suite (cold prompts to ~125K tokens), only for configurations that reached 125K.
- The longgen and e2e suites ran only for finalists, and a prefix cache can keep growing across their requests, so
  their peaks are listed per run but never ranked.
- Engines that allocate the KV cache for their configured context at start-up (llama.cpp, Tokspur) show almost no
  growth with depth. The others grow with the prompt.

## Isolation and production safety

One engine resident at a time. On the reference Mac a production server is stopped before each session and restored
afterwards; a detached guardian restores it if the session dies (crash, kill, interrupted battery). Engines run from
isolated directories with throwaway API keys and telemetry disabled; nothing here downloads weights.

## What V2 does not claim

- Single machine (Mac Studio M5 Max 128 GB). MacBooks may throttle on long runs.
- Batch size 1 unless a table says otherwise; no server-capacity planning.
- Vendor-reported figures are quoted separately with their conditions and never mixed into measured tables.
