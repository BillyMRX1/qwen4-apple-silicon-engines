# Greedy exactness, Track A (same UD-Q8_K_XL weights), first divergence vs llama.cpp b13170 without speculation

Token index (Qwen4 tokenizer) of the first differing token in a 512-token greedy reply, per decode category;
`=` identical. One prompt per category, thinking off.

| config | prose | python | csharp | rust | json | reasoning | toolcall |
|---|---|---|---|---|---|---|---|
| llama.cpp + DFlash2 (incoai) | 68 | 403 | = | 189 | 93 | 66 | 112 |
| llama.cpp + DFlash2 (incoai, probabilistic draft) | 68 | 403 | = | 189 | 93 | 66 | 112 |
| llama.cpp + DFlash2 (RadixArk) | 68 | 403 | = | 189 | 93 | 66 | 112 |
| llama.cpp + MTP | 44 | 295 | 285 | 184 | 93 | 66 | 15 |
| Splash + DFlash2 (RadixArk), int8 KV | 31 | 0 | 60 | 28 | 38 | 28 | 14 |

Reading:
- Speculative decoding in llama.cpp keeps the greedy text identical for tens to hundreds of tokens, then a single token
  flips. The three DFlash2 variants flip at exactly the same positions, so the **draft model does not affect the
  output**; the change comes from the target's batched verification arithmetic (different kernel shapes than
  one-token decode), which can resolve near-ties differently. This is the expected numerical behaviour of
  speculative decoding with floating-point kernels, not evidence of a changed output distribution; the quality
  suite is the distribution-level check.
- Splash (different kernels and int8 KV) diverges from llama.cpp much earlier, as two different engines on the same
  weights normally do. Identity across engines is not expected and is not used as a quality criterion.
