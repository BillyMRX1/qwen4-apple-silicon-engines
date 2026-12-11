"""Convert a Qwen4-35B-A3B DFlash2 draft (safetensors) to GGUF for llama.cpp `--spec-type draft-dflash2`.

Workaround for llama.cpp b13170 (`b03a763`): `convert_hf_to_gguf.py <draft> --target-model-dir <qwen4>` fails with
`TypeError: super(type, obj): obj must be an instance or subtype of type`, because the DFlash converter calls
`Qwen4ExpTextModel.set_vocab(self)` on a DFlash instance and that method uses zero-argument `super()`.
This wrapper patches only that vocab step in memory (the upstream files are not modified):
  * Qwen4ExpTextModel.set_vocab calls its parent's implementation explicitly (same tokenizer-compat/ handling);
  * the DFlash class gets Qwen4's pre-tokenizer detection (`qwen4` when tokenizer.json has ignore_merges).
Everything else is the stock converter. The Qwen4 tokenizer config names `TokenizersBackend`, so the converter venv
needs transformers>=5 (llama.cpp pins 4.57.6). Verify the result with --check against the target GGUF.

usage: python convert_dflash2_qwen4.py LLAMA_CPP_DIR DRAFT_DIR TARGET_HF_DIR OUT.gguf
       python convert_dflash2_qwen4.py --check DRAFT.gguf TARGET.gguf LLAMA_CPP_DIR
"""
from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path


def convert(llama_dir: Path, draft: str, target: str, out: str):
    sys.path.insert(0, str(llama_dir))
    sys.path.insert(0, str(llama_dir / "gguf-py"))
    from conversion import qwen as q
    from conversion import qwen4exp as q4

    cls = q4.Qwen4ExpTextModel
    parent = next(c for c in cls.__mro__[1:] if "set_vocab" in c.__dict__)

    def set_vocab(self):
        compat = self.dir_model / "tokenizer-compat"
        if (self.dir_model / "tokenizer.json").is_file() or not (compat / "tokenizer.json").is_file():
            return parent.set_vocab(self)
        saved, self.dir_model = self.dir_model, compat
        try:
            parent.set_vocab(self)
        finally:
            self.dir_model = saved

    base_pre = q.DFlashModel.get_vocab_base_pre

    def get_vocab_base_pre(self, tokenizer):
        res = base_pre(self, tokenizer)
        tj = self.dir_model / "tokenizer.json"
        if res == "qwen35" and tj.is_file() and json.loads(tj.read_text(encoding="utf-8")).get("model", {}).get("ignore_merges"):
            res = "qwen4"
        return res

    cls.set_vocab = set_vocab
    q.DFlashModel.get_vocab_base_pre = get_vocab_base_pre
    sys.argv = ["convert_hf_to_gguf.py", draft, "--target-model-dir", target, "--outtype", "bf16", "--outfile", out]
    runpy.run_path(str(llama_dir / "convert_hf_to_gguf.py"), run_name="__main__")


def check(draft_gguf: str, target_gguf: str, llama_dir: Path):
    """The draft's vocabulary must match the target's token-for-token (llama.cpp also checks this at load)."""
    sys.path.insert(0, str(llama_dir / "gguf-py"))
    from gguf import GGUFReader

    def vocab(p):
        r = GGUFReader(p)
        f = r.fields
        toks = f["tokenizer.ggml.tokens"]
        tokens = [bytes(toks.parts[i]).decode("utf-8", "replace") for i in toks.data]
        pre = bytes(f["tokenizer.ggml.pre"].parts[-1]).decode() if "tokenizer.ggml.pre" in f else None
        return tokens, pre, r
    dt, dpre, dr = vocab(draft_gguf)
    tt, tpre, _ = vocab(target_gguf)
    same = dt == tt[: len(dt)] and len(dt) == len(tt)
    print(json.dumps({"draft_tokens": len(dt), "target_tokens": len(tt), "identical_token_list": same,
                      "draft_pre": dpre, "target_pre": tpre,
                      "draft_arch": bytes(dr.fields["general.architecture"].parts[-1]).decode()}))
    return same and dpre == tpre


if __name__ == "__main__":
    if sys.argv[1] == "--check":
        ok = check(sys.argv[2], sys.argv[3], Path(sys.argv[4]))
        sys.exit(0 if ok else 1)
    convert(Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4])
