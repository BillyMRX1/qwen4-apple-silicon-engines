# Redactions in published raw records

The raw records are published as recorded, with two narrow exceptions. Both were applied before publication, to every
commit in the history, by plain text substitution. No measured value was changed.

## 1. Email addresses in model-generated text

- **What:** the `json` decode prompt asks the model to produce sample customer records. Its outputs (the `text` field
  of `results/*/raw/perf_*_{sampled,greedy}_*.jsonl` records with `"label": "json"`) contained 14 distinct invented
  email addresses on real email domains, such as gmail.com and outlook.com.
- **Why:** they are fictional, but they may coincide with real people's addresses.
- **How:** each address was replaced by a placeholder of **exactly the same length**: `x` repeated, then
  `@example.com` (a reserved domain). For example, a 20-character address became `xxxxxxxx@example.com`.
- **Integrity:**
  - Text length is unchanged, so `content_chars` still matches the stored text.
  - Token counts, timings and rates come from the stream at run time and are stored separately, so they are
    unaffected.
  - The decode suite is not graded, so no pass/fail value depends on this text.

## 2. Machine-specific temporary paths

- **What:** some quality records (`results/*/raw/quality_*.jsonl`, `detail` field) contain Python tracebacks from
  failed HumanEval checks. Those tracebacks included the per-user macOS temporary directory
  (`/var/folders/<id>/<id>/T/`).
- **How:** the directory prefix was replaced by `$TMPDIR/`. File names and line numbers after it are unchanged.
- **Integrity:** pass/fail values were recorded at run time and are unaffected.

Nothing else in `results/` was altered after measurement.
