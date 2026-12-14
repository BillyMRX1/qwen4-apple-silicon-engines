# Third-party notices

This repository redistributes the following third-party material. Model weights and inference engines are **not**
redistributed. They are referenced by name and revision only, and each keeps its own license.

## HumanEval

- Source: https://github.com/openai/human-eval @ `b9453e8f1865df0a0057a1383767caa400acfbcf`
- File: `tasks/public/data/HumanEval.jsonl.gz` (unmodified; SHA-256 in `tasks/public/data/SOURCES.txt`)
- Use: 20 problems (every 8th) are used as a public quality check. Prompts and model outputs for those problems
  appear in `results/*/raw/quality_*.jsonl`.
- Citation: Chen et al., "Evaluating Large Language Models Trained on Code", 2021.

```
The MIT License

Copyright (c) OpenAI (https://openai.com)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

## GSM8K (grade-school-math)

- Source: https://github.com/openai/grade-school-math @ `3101c7d5072418e28b9008a6636bde82a006892c`
- File: `tasks/public/data/gsm8k_test.jsonl` (unmodified test split; SHA-256 in `tasks/public/data/SOURCES.txt`)
- Use: 20 problems (every 65th) are used as a public quality check.
- Citation: Cobbe et al., "Training Verifiers to Solve Math Word Problems", 2021.

```
MIT License

Copyright (c) 2021 OpenAI

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.```

## Material quoted for reference

`docs/qualification.md` quotes published performance figures from engine vendors and community posts, with their
sources, so they can be compared with the measurements here. These are short factual citations. No third-party code
or documentation is copied into this repository.

The long-context prompts are built at run time from a local clone of llama.cpp (MIT) named in `configs/local.toml`.
That source text is not stored in the raw records or anywhere else in this repository.
