# Public reproducibility workloads

Everything here can be published and reproduced. Hidden tests for the agent tasks live next to each task in
`tasks/agent/` (they are applied only after the agent finishes). The owner's unpublished quality task set is
**not** part of this repository (it is loaded from the git-ignored `v2/private/` folder when present, and only its
aggregate scores are reported).

| Data | Source | License | Pinned commit | Used as |
|---|---|---|---|---|
| `data/HumanEval.jsonl.gz` | [openai/human-eval](https://github.com/openai/human-eval) | MIT | `b9453e8f` | 20 problems (every 8th), unit tests run after generation |
| `data/gsm8k_test.jsonl` | [openai/grade-school-math](https://github.com/openai/grade-school-math) | MIT | `3101c7d5` | 20 problems (every 65th), exact numeric answer |

SHA-256 of both files: `data/SOURCES.txt`. Other public quality items (multi-file repository questions, instruction
checks, multi-tool calls, Indonesian/Japanese/English tasks, needle retrieval on synthetic logs) are defined in
`harness/quality.py`.

Copyright notices: HumanEval © OpenAI, MIT License. GSM8K © 2021 OpenAI, MIT License.
