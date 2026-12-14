# Qwen4-35B-A3B engine qualification (Apple Silicon only), 2026-12-11, updated 2026-12-12

Weight policy: 8-bit-class weights are the production preference (Tracks A and B). On 2026-12-11 the owner widened
the **experimental** scope to a max-performance Track X in which 4-bit weights are allowed (minimum necessary
downloads). 4-bit results are never ranked against Track A/B without their quality scores.
Machine: Mac Studio M5 Max, 40-core GPU, 128 GB, macOS 27.3. `iogpu.wired_limit_mb` 114688, unchanged.

Labels: **[src]** read from the engine's source code at the stated commit · **[doc]** engine's own documentation ·
**[vendor]** vendor-published benchmark · **[community]** user report · **[local]** verified on this Mac.

## Local weights (reused, not downloaded)

| File | Format | Notes |
|---|---|---|
| `unsloth/Qwen4-35B-A3B-GGUF` @ `baa46a43` `UD-Q8_K_XL` (2 shards, 58 GB on disk) | GGUF `qwen4exp`, file_type 7 | **[local]** tensor types: routed experts **Q8_0** (40 layers) + 1 BF16 (MTP block), shared experts / attention / GDN / `ssm_out` **BF16**, `token_embd` / `output` / PLE table Q8_0. 41 blocks (40 + MTP). Upstream repo has since moved to `3260a77d`. |
| `mmproj-F16.gguf` (same snapshot) | vision projector | |
| `incoai/Qwen4-35B-A3B-DFlash2` @ `c5a9152` | DFlash2 drafter, 81 BF16 tensors | Splash's default draft |
| local MTP head GGUF (Q8_0, from the production setup) | MTP head | llama.cpp production MTP |

## Downloads (owner-approved, 8-bit class only)

| Repo @ revision | Size | For | Quantization |
|---|---:|---|---|
| `mlx-community/Qwen4-35B-A3B-oQ8e-mtp` @ `a6ecad02` | 62.1 GB | oMLX | MLX affine 8-bit g64 (389 module overrides, all 8-bit) |
| `Dankpaws/Qwen4-35B-A3B-DankAttn-Prime` @ `5c633316` | 62.7 GB | DankAttn | experts + GDN/attn input projections 8-bit, other dense FP16, 8-bit n-gram table; ships its own DFlash2 + MTP packs |
| `Youssofal/Qwen4-35B-A3B-MTPLX-Optimized-Quality` @ `2cf058a4` | 52.2 GB | MTPLX | MLX affine 8-bit g64 (282 overrides, all 8-bit) |
| `RadixArk/Qwen4-35B-A3B-Dflash2` @ `162f0a55` | 0.79 GB | oMLX DFlash2 (and a Splash draft experiment) | BF16 drafter. **[local]** Same config and tensor layout as incoai's draft, but **all 81 tensors have different data**: a different checkpoint. |

Track X downloads (approved 2026-12-11, 4-bit, minimum set): `ggml-org/Qwen4-35B-A3B-GGUF` Q4_K @ `a13293c9`
(32.9 GB; one file shared by Tokspur, Splash and llama.cpp), `san-digital/Qwen4-35B-A3B-tokspur-DFlash2` @ `61ca6a6f`
(1.2 GB), `mlx-community/Qwen4-35B-A3B-4bit` @ `8f55c017` (32 GB; mometal and oMLX), `trymirai/Qwen4-35B-A3B-M` @
`4d3b9b02` (31.5 GB; uzu). Not downloaded: MTPLX Bare-Speed, `nace-ai/...-MLX-4bit`.

## Matrix

| Engine | Version / commit | Qwen4 | Loads existing UD-Q8_K_XL | 8-bit option | Accel | API | License | Status |
|---|---|---|---|---|---|---|---|---|
| **llama.cpp** | prod: Unsloth build 13019 `2b6867fad`; upstream latest `b13170` | yes | **yes** [local] | UD-Q8_K_XL | MTP (n_max 3) | OpenAI | MIT | **Track A** (historical data + rerun if needed) |
| **Splash** | 1.8.0 (pinned, production) | yes (since 1.7.6) | **yes** [local] | UD-Q8_K_XL, int8/bf16 KV | DFlash2 (incoai; RadixArk layout-compatible) | OpenAI + Anthropic | Apache-2.0 | **Track A** (production) |
| **Tokspur** | v0.8.0 `b2be147` | yes | **no** [src `native/src/model.cpp`]: routed experts must be Q4_K (12) / Q5_K (13); attention/shared must be Q8_0; exact tensor set required ("Qwen4 requires the raw Q4_K GGUF shards or Planar Pack v3"). UD-Q8_K_XL has Q8_0 experts, BF16 dense, and a 41st block → rejected | **none** | own DFlash2 drafter, 98K draft vocab | OpenAI | Apache-2.0 | **Track X** (Q4_K). Speed and DFlash2 presets measured; direct mode as baseline. Rejects the OpenAI `store` field (HTTP 400): Pi needs `supportsStore: false` |
| **mometal** | `1d0bf89` (2026-12-08), v1.5 | yes | **no** (MLX safetensors only) [src `qwen4_load.mm`: `q4m::load_q4w`, `quant_desc = "4-bit affine g64 (mlx)"`] | **none** | DFlash2 (RadixArk), ANE prefill, MTP | OpenAI + Anthropic, single lane | MIT | **Track X** (MLX 4-bit). Fastest measured decode (291 tok/s median) |
| **uzu / Mirai** | 0.7.13 | yes | no (Mirai formats) | **none for Qwen4** (only `-M` 31.5 GB, `-S` 23.7 GB; an `-L` exists for Qwen3.8-27B only) | spec. decoding | OpenAI | MIT | **Failed** [local]: `server --model <local dir>` exits with "Unable to load model: can not get encoding config" (3 attempts). Loading by repo id may need Mirai's catalog service and a second download; not attempted without approval |
| **Kapitsa** | 0.2.45 `8c93192` (latest release) | README says yes; **no Qwen4-35B catalog entry even on main** | **no** [local]: `kapitsa import` → "is a qwen4exp model; Kapitsa imports the Qwen3.5 family …" | its importer maps Q8_0 → 8-bit, but not for qwen4exp | KFlash | OpenAI + Anthropic | Apache-2.0 | **Unsupported** (released build) |
| **oMLX** | 0.8.6rc1 wheel (sha256 `66e55216…`), native kernels all available [local] | yes | no (MLX), but can host Splash as an external engine | **oQ8e** (8-bit) | DFlash2 (RadixArk), MTP | OpenAI + Anthropic | Apache-2.0 | **Track B (8-bit)**; also Track X with MLX 4-bit |
| **DankAttn** | `f337e81` v2026.12.10, built [local] | yes | no (own packs) | **W8** (51.5 GB), **Prime** (62.7 GB, 8-bit + FP16) | DFlash2 + MTP, restricted draft vocab | OpenAI | MIT | **Track B (8-bit)**. Weight hashes verified against HF LFS [local]. Caveat [doc]: gated only on M5 Ultra; M5 Max "untested"; M4 Max gives wrong Qwen4 output |
| **MTPLX** | 3.0.0 (PyPI) | yes (new in 3.0.0) | no (own packs) | **Optimized-Quality** (8-bit g64, 52.2 GB) | DFlash2 ("lossless", vendor term) + MTP | OpenAI + Anthropic | Apache-2.0 | **Track B (8-bit)**; also Track X with MLX 4-bit |
| **Warpgrid** | v0.7.5+ | yes | ? | NVFP4 / FP8 (no Q8 GGUF documented) | DFlash2 | OpenAI | NOASSERTION | Not prioritised: its own M5 Max figure is 78.7 tok/s in its "lossless" mode, 123.4 with `--fast-fp8` + DF2 (c=1), below Splash |
| **Strata** | Niko1221/Strata main | CUDA/HIP only for Qwen4 | Mac engine runs only the Qwen3.8-Flash-Next family [doc `docs/MAC.md`] | n/a on Mac | MTP/DFlash2 | OpenAI + Anthropic | MIT | **Unsupported on Apple Silicon for Qwen4** |
| **Gufo** | gufo-org/gufo | yes | — | — | — | — | MIT | **Out of scope**: AMD Strix Halo only |
| **Quasar** | — | — | — | — | — | — | — | **No public inference engine found** (GitHub/web search 2026-12-11) |
| **MLX-LM** | 0.32.2 (2026-10-16) | predates Qwen4 (2026-12-03) | no | — | — | — | MIT | Reference only (V1 Qwen3 data) |

## External claims (as published; our measurements are in the report)

| Claim | Source | Conditions that matter |
|---|---|---|
| Tokspur 404.97 tok/s (98K draft vocab), 392.42 tok/s (full vocab), "9.1×" vs direct 43.30, 344.0 tok/s HTTP | [vendor] tokspur README + tokspur.com/results, /results/methodology | **Q4_K** weights; **MacBook Pro** M5 Max; native worker timer, first-to-last token (prefill excluded); 6 undisclosed prompts = **278 token intervals in total** (~46 tokens per prompt); 392.42 = median of 3 passes, 405 = 2 runs, direct mode ran once; temperature, thinking and acceptance not stated. 9.1× exceeds the 8-tokens-per-round ceiling of a 7-token draft, which implies the "direct mode" baseline is slower than a competitive plain decode (Splash/llama plain decode on Q8 here: 66–107 tok/s). HTTP 344 = 256-token reply with all 2,059 prompt tokens cached. |
| mometal 231–235 (C++), 304–315 (Python LRU, high acceptance) | [vendor] mometal README, docs/benchmarks.md | **M4 Max 48 GB**, MLX **4-bit**, greedy, single lane. Its own head-to-head (Qwen3.8-27B, M4 Max) has **Splash 1.7.3 decoding 9.3% faster** than mometal at defaults. |
| uzu 236, Splash 1.7.6 211, oMLX 172, Kapitsa 153, llama.cpp 105 tok/s | [vendor] Mirai chart, 2026-12-06 | M5 Max 128 GB, Qwen4 **Mirai-M** (4-bit class, ~20 GB resident); spec. decoding on |
| DankAttn Prime 218.3 / oMLX oQ8e 223.7 / mlx-serve 8-bit 204.5 tok/s | [vendor, DankAttn] docs/benchmarks/qwen4-8bit-comparison.md | **M5 Ultra** (≈2× M5 Max bandwidth), 8-bit class, T=1.0, 256 tokens, 110 prompts × 3. Spec. off: oMLX 178.6, mlx-serve 143.7, DankAttn 108.8 |
| MTPLX 203.4 tok/s, Qwen4 Bare-Speed BF16 (4-bit-class pack), uncapped coding | [vendor] PyPI description, 3.0.0 | MacBook Pro M5 Max |
| Splash community 247.4 tok/s **peak** | [community] incoai/splash discussion #1063 | **M5 Pro**, custom 5.2-bit QAT MLX checkpoint, thinking off, peak not median |
| Kapitsa 351 tok/s | [vendor] Kapitsa README | **Qwen3.6-35B-A3B** (different model), M5 Max |

The 300–400 tok/s figures circulating for "35B-A3B" are Qwen3.6-35B-A3B numbers (Kapitsa 351) or Tokspur's short,
4-bit native-timer runs. Every other published Qwen4 figure, at any precision, is 200–240 tok/s on M5 Max or M5 Ultra.

## Outcome (2026-12-12)

Measured results, failures and the reproduction of the external claims are in
[`../results/2026-12-12/REPORT.md`](../results/2026-12-12/REPORT.md). Short version: Tokspur's advertised 390–405 tok/s was **not reproduced under our tested conditions** (Tokspur's own
timer gave a median of 185–192 tok/s on this M5 Max). That does not show the published figure is wrong: the vendor's
prompts are undisclosed and its machine and settings differ. Rates near 400 tok/s occurred here only for mometal and
Splash on 4-bit weights with highly predictable code, and the highest (mometal, 396.5 tok/s) was a single sustained
run.
