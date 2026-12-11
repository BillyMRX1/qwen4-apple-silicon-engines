"""V2 quality suite against one running engine configuration.

Two clearly separated task sets (every record carries `visibility`):

`public` (reproducible by anyone; everything is in this repository or a pinned MIT-licensed public dataset):
  humaneval 20 (HumanEval, hidden unit tests), gsm8k 20 (GSM8K, exact numeric answer), multifile 4 (repository
  understanding), instruction 3 (programmatic format checks), tool 2 (parallel and nested arguments),
  multilingual 6 (Indonesian / Japanese / English, term and script checks), longctx 2 (needles at 32K and 120K).
`private` (the owner's unpublished task set; only loaded when v2/private/llb exists, never committed):
  reproduces the historical 2026-12-11 102-request suite item-for-item (`core`) plus 3 multilingual tasks.
  Only aggregate scores from it are published.

All requests: `reasoning_effort: low`, T=1.0, top_p 0.95, top_k 20 (identical to the historical suite).
Every output is also scanned for generation loops (repeated lines or n-grams).

usage: python harness/quality.py CONFIG [--sets public,core] [--reps 2] [--out DIR]
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V2))
sys.path.insert(0, str(V2 / "private"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RESULTS, MemWatch, server_pids, stream_chat, work_dir  # noqa: E402
from engines import engine_version, resolve  # noqa: E402

try:  # private, unpublished task set (owner approval required before publishing)
    from llb.tasks import MULTILINGUAL_TASKS, LongContextTask, build_needle_prompt  # noqa: E402
    from llb.tasks_v2 import CODING_TASKS_V2, JSON_TASKS_V2, REASONING_TASKS_V2, TOOL_TASKS_V2  # noqa: E402
    from llb.verifiers import (verify_coding_pytest, verify_contains_all, verify_exact_answer,  # noqa: E402
                               verify_json_schema, verify_tool_call)
    HAVE_PRIVATE = True
except ImportError:
    HAVE_PRIVATE = False

PUBLIC_DATA = V2 / "tasks" / "public" / "data"


def _final_number(text: str):
    m = re.findall(r"FINAL_ANSWER:\s*\$?(-?[\d,]*\.?\d+)", text)
    if not m:
        return None
    try:
        return float(m[-1].replace(",", ""))
    except ValueError:
        return None


def humaneval_tasks(n=20):
    rows = [json.loads(x) for x in gzip.open(PUBLIC_DATA / "HumanEval.jsonl.gz", "rt")]
    pick = rows[:: max(1, len(rows) // n)][:n]  # deterministic: every 8th problem
    return [(r["task_id"].replace("/", "_"), r) for r in pick]


def check_humaneval(text: str, prob: dict):
    m = re.findall(r"```(?:python)?\n(.*?)```", text, re.S)
    code = max(m, key=len) if m else text
    if f"def {prob['entry_point']}" not in code:
        code = prob["prompt"] + code
    prog = code + "\n\n" + prob["test"] + f"\n\ncheck({prob['entry_point']})\n"
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "t.py"
        f.write_text(prog)
        try:
            r = subprocess.run([sys.executable, "-I", str(f)], capture_output=True, text=True, timeout=20, cwd=td)
        except subprocess.TimeoutExpired:
            return False, 0.0, "timeout"
    return r.returncode == 0, float(r.returncode == 0), (r.stderr or r.stdout)[-200:]


def gsm8k_tasks(n=20):
    rows = [json.loads(x) for x in open(PUBLIC_DATA / "gsm8k_test.jsonl")]
    pick = rows[:: max(1, len(rows) // n)][:n]  # deterministic: every 65th problem
    return [(f"gsm8k_{i * (len(rows) // n)}", r["question"], float(r["answer"].split("####")[-1].strip().replace(",", "")))
            for i, r in enumerate(pick)]


def public_needle_prompt(n_tokens: int, key: str, value: str) -> str:
    """Deterministic synthetic service logs (~33 Qwen4 tokens per line) with one fact at ~55% depth."""
    lines, n_lines = [], n_tokens // 33
    for i in range(n_lines):
        if i == int(n_lines * 0.55):
            lines.append(f"[config] The value of {key} is {value}.")
        lines.append(f"2026-12-{1 + i % 28:02d} 10:{i % 60:02d} svc-{i % 17} handled request {i} in {(i * 7) % 900} ms")
    return ("Below is a long service log.\n\n" + "\n".join(lines) +
            f"\n\nWhat is the value of {key}? End with `FINAL_ANSWER: <value>`.")

# ---------------------------------------------------------------- core extras (identical to the historical suite)
MINI_REPO = {
    "shop/config.py": "TAX_RATE = 0.0825\nFREE_SHIPPING_THRESHOLD = 75\nSHIPPING_FLAT = 6.5\nAUDIT_SINK = 'audit.log'\n",
    "shop/pricing.py": (
        "from shop.config import TAX_RATE, FREE_SHIPPING_THRESHOLD, SHIPPING_FLAT\n\n"
        "def subtotal(items):\n    return sum(i['price'] * i['qty'] for i in items)\n\n"
        "def shipping(sub):\n    return 0 if sub > FREE_SHIPPING_THRESHOLD else SHIPPING_FLAT\n\n"
        "def total(items, coupon=None):\n    sub = subtotal(items)\n    if coupon == 'HALFSHIP':\n"
        "        ship = shipping(sub) / 2\n    else:\n        ship = shipping(sub)\n"
        "    return round(sub * (1 + TAX_RATE) + ship, 2)\n"),
    "shop/audit.py": (
        "from shop.config import AUDIT_SINK\n\n_buffer = []\n\n"
        "def record(event, **fields):\n    _buffer.append((event, fields))\n    if len(_buffer) >= 3:\n        flush()\n\n"
        "def flush():\n    with open(AUDIT_SINK, 'a') as fh:\n        for e, f in _buffer:\n            fh.write(f'{e} {f}\\n')\n"
        "    _buffer.clear()\n"),
    "shop/orders.py": (
        "from shop import audit, pricing\nfrom shop.inventory import reserve\n\n"
        "def checkout(user, items, coupon=None):\n    for it in items:\n        reserve(it['sku'], it['qty'])\n"
        "    amount = pricing.total(items, coupon)\n    audit.record('checkout', user=user, amount=amount)\n    return amount\n"),
    "shop/inventory.py": (
        "STOCK = {'A1': 5, 'B2': 0, 'C3': 12}\n\nclass OutOfStock(Exception):\n    pass\n\n"
        "def reserve(sku, qty):\n    if STOCK.get(sku, 0) < qty:\n        raise OutOfStock(sku)\n    STOCK[sku] -= qty\n"),
}
REPO_TEXT = "\n".join(f"### FILE {p}\n```python\n{c}```" for p, c in MINI_REPO.items())
MULTIFILE = [
    ("mf_total", REPO_TEXT + "\n\nWhat does `checkout('ann', [{'sku':'A1','price':20,'qty':3}], coupon='HALFSHIP')` return? "
     "End with `FINAL_ANSWER: <number>`.", "68.2"),
    ("mf_exception", REPO_TEXT + "\n\nCalling `checkout('bo', [{'sku':'B2','price':10,'qty':1}])` raises an exception. "
     "Give the exception class name only. End with `FINAL_ANSWER: <ClassName>`.", "OutOfStock"),
    ("mf_flush", REPO_TEXT + "\n\nStarting from an empty audit buffer, how many successful `checkout` calls are needed "
     "before anything is written to the file named by AUDIT_SINK? End with `FINAL_ANSWER: <integer>`.", 3),
    ("mf_threshold", REPO_TEXT + "\n\nWhat is the shipping charge (before any coupon) for an order whose subtotal is "
     "exactly 75? End with `FINAL_ANSWER: <number>`.", "6.5"),
]


def _if_bullets(t):
    lines = [x for x in t.strip().splitlines() if x.strip()]
    return len(lines) == 3 and all(x.lstrip().startswith("- ") for x in lines) and t == t.lower()


def _if_json_only(t):
    try:
        d = json.loads(t.strip())
    except Exception:  # noqa: BLE001
        return False
    return isinstance(d, dict) and set(d) == {"risk", "mitigation"} and len(d["mitigation"].split()) <= 12


def _if_words(t):
    w = re.findall(r"\b\w+\b", t)
    return 20 <= len(w) <= 40 and "memory" not in t.lower() and t.strip().endswith("DONE")


INSTRUCTION = [
    ("if_bullets", "Give exactly three bullet points (each line starting with '- '), all in lowercase, no other "
     "text, listing reasons a CI build can be flaky.", _if_bullets),
    ("if_json_only", "Reply with only a raw JSON object (no code fences, no prose) with exactly two keys: "
     "'risk' (string) and 'mitigation' (string, at most 12 words), about deploying on Fridays.", _if_json_only),
    ("if_words", "In 20 to 40 words, explain what a prefix cache does in an LLM server. Do not use the word "
     "'memory'. End your reply with the exact token DONE.", _if_words),
]
MULTI_TOOL = [{
    "type": "function", "function": {"name": "read_file", "description": "Read a file from the repo.",
                                     "parameters": {"type": "object", "properties": {"path": {"type": "string"}},
                                                    "required": ["path"]}}}, {
    "type": "function", "function": {"name": "run_tests", "description": "Run pytest on a path.",
                                     "parameters": {"type": "object", "properties": {
                                         "path": {"type": "string"},
                                         "options": {"type": "object", "properties": {
                                             "verbose": {"type": "boolean"}, "keyword": {"type": "string"}}}},
                                         "required": ["path"]}}}]
MULTI_TOOL_TASKS = [
    ("tool_parallel_reads", "Read both `src/app.py` and `src/util.py` now. Call the tools; do not answer in prose.",
     lambda tcs: sorted(json.loads(t["function"]["arguments"]).get("path") for t in tcs
                        if t["function"]["name"] == "read_file") == ["src/app.py", "src/util.py"]),
    ("tool_nested_args", "Run the tests in `tests/test_api.py` verbosely, only those matching the keyword 'auth'.",
     lambda tcs: any(t["function"]["name"] == "run_tests" and
                     json.loads(t["function"]["arguments"]).get("path") == "tests/test_api.py" and
                     (json.loads(t["function"]["arguments"]).get("options") or {}).get("verbose") is True and
                     (json.loads(t["function"]["arguments"]).get("options") or {}).get("keyword") == "auth"
                     for t in tcs)),
]
LONG = ([LongContextTask("needle_32k", 32768, "QUARTZ-LEDGER-77", "3318-KAPPA-42"),
         LongContextTask("needle_120k", 120000, "OBSIDIAN-VAULT-19", "9025-SIGMA-07")] if HAVE_PRIVATE else [])
PUBLIC_LONG = [("pub_needle_32k", 32768, "RELAY_SALT", "7731-ORBIT-05"),
               ("pub_needle_120k", 120000, "VAULT_PEPPER", "4410-DELTA-88")]


def exact(text: str, expected):
    """Public exact-answer check on the last `FINAL_ANSWER:` line (numbers compared numerically)."""
    m = re.findall(r"FINAL_ANSWER:\s*`?([^`\n]+)", text)
    if not m:
        return False, 0.0, "no FINAL_ANSWER"
    got = m[-1].strip().rstrip(".").strip()
    try:
        ok = abs(float(got.replace(",", "").lstrip("$")) - float(expected)) < 1e-6
    except ValueError:
        ok = got.lower() == str(expected).lower()
    return ok, float(ok), f"got {got!r}"

# ---------------------------------------------------------------- multilingual (V2 additions)
_JA = re.compile(r"[぀-ヿ一-鿿]")
_ID_WORDS = {"yang", "dan", "untuk", "adalah", "dengan", "pada", "ini", "itu", "dari", "akan", "tidak", "dalam"}


def ja_ratio(t):
    chars = [c for c in t if not c.isspace() and not c.isdigit() and c not in ".,:;!?()[]{}'\"-_/*`#"]
    return sum(bool(_JA.match(c)) for c in chars) / max(1, len(chars))


def id_markers(t):
    return sum(1 for w in re.findall(r"[a-zA-Z]+", t.lower()) if w in _ID_WORDS)


ML_EXTRA = [
    ("ml_id_explain", "Jelaskan dalam Bahasa Indonesia, 3 sampai 5 kalimat, apa itu cache prefiks pada server LLM. "
     "Wajib menyebut kata 'cache' dan 'prompt'. Jangan gunakan bahasa lain.",
     lambda t: all(w in t.lower() for w in ("cache", "prompt")) and id_markers(t) >= 4 and ja_ratio(t) < 0.02),
    ("ml_id_math", "Sebuah tim memiliki 3 server dan masing-masing server memiliki memori 128 GB. Berapa total memori "
     "semuanya? Jawab dalam Bahasa Indonesia lalu akhiri dengan 'JAWABAN: <angka>'.",
     lambda t: re.search(r"JAWABAN:\s*384\b", t) is not None and id_markers(t) >= 2),
    ("ml_id_code_review", "Tinjau kode Python berikut dan jelaskan bug-nya dalam Bahasa Indonesia, lalu tulis versi yang "
     "benar.\n\n```python\ndef rata_rata(nilai):\n    return sum(nilai) / len(nilai) - 1\n```",
     lambda t: "len(nilai)" in t and id_markers(t) >= 3 and re.search(r"sum\(nilai\)\s*/\s*len\(nilai\)(?!\s*-\s*1)", t) is not None),
    ("ml_ja_memory", "日本語で答えてください。128GBのメモリから16GBをOS用に残すと、モデルに使えるのは何GBですか。"
     "数字を含めて一文で答えてください。",
     lambda t: "112" in t and ja_ratio(t) > 0.5),
    ("ml_ja_translate", "次の英文を自然な日本語に翻訳してください。翻訳文だけを出力してください：\n"
     "'The build failed because the test timed out after 30 seconds.'",
     lambda t: "30" in t and ("テスト" in t or "試験" in t) and ja_ratio(t) > 0.5),
    ("ml_ja_to_en", "次の文を英語に翻訳してください。英語の翻訳だけを出力してください：「サーバーは午前3時に再起動されました。」",
     lambda t: "server" in t.lower() and "3" in t and ja_ratio(t) < 0.05),
]


# ---------------------------------------------------------------- loop detection
def loop_suspect(text: str) -> bool:
    """Flag degenerate repetition: one non-trivial line repeated 5+ times, or one 12-word window 4+ times."""
    lines = [x.strip() for x in text.splitlines() if len(x.strip()) > 20]
    if lines and Counter(lines).most_common(1)[0][1] >= 5:
        return True
    words = text.split()
    grams = Counter(" ".join(words[i:i + 12]) for i in range(0, max(0, len(words) - 12)))
    return bool(grams) and grams.most_common(1)[0][1] >= 4


def ask(cfg, user, seed, tools=None, max_tokens=16384):
    body = {"model": cfg["model_id"], "messages": [{"role": "user", "content": user}], "max_tokens": max_tokens,
            "temperature": 1.0, "top_p": 0.95, "top_k": 20, "seed": seed, "reasoning_effort": "low"}
    if tools:
        body["tools"] = tools
    return stream_chat(cfg["base"], body, cfg["key"], timeout=900)


def safe(fn, *a):
    try:
        return fn(*a)
    except Exception as e:  # noqa: BLE001
        return False, 0.0, f"verifier error: {e!r}"


def check_multi(r, check):
    try:
        ok = bool(r["tool_calls"]) and bool(check(r["tool_calls"]))
    except Exception as e:  # noqa: BLE001  invalid JSON arguments count as failure
        return False, 0.0, f"invalid tool call: {e!r} {json.dumps(r['tool_calls'])[:300]}"
    return ok, float(ok), json.dumps(r["tool_calls"])[:300]


def _fmt(c):
    return lambda r: (lambda ok: (ok, float(ok), r["content"][:200]))(bool(c(r["content"])))


def jobs_for(sets):
    """(visibility, category, task_id, prompt, tools, verify) tuples."""
    jobs = []
    if "core" in sets:  # historical 102-request suite: private items + the public items it always contained
        if not HAVE_PRIVATE:
            raise SystemExit("set `core` needs the private task set in v2/private/llb")
        for t in CODING_TASKS_V2:
            jobs.append(("private", "coding", t.task_id, t.prompt, None, lambda r, t=t: safe(verify_coding_pytest, r["content"], t.test_code)))
        for t in REASONING_TASKS_V2:
            jobs.append(("private", "reasoning", t.task_id, t.prompt, None, lambda r, t=t: safe(verify_exact_answer, r["content"], t.expected)))
        for t in JSON_TASKS_V2:
            jobs.append(("private", "json", t.task_id, t.prompt, None,
                         lambda r, t=t: safe(verify_json_schema, r["content"], t.required_keys, t.value_checks)))
        for t in TOOL_TASKS_V2:
            jobs.append(("private", "tool", t.task_id, t.prompt, t.tools,
                         lambda r, t=t: safe(verify_tool_call, r["tool_calls"], t.expected_name, t.required_args, t.arg_checks)))
        for tid, prompt, check in MULTI_TOOL_TASKS:
            jobs.append(("public", "tool", tid, prompt, MULTI_TOOL, lambda r, c=check: check_multi(r, c)))
        for tid, prompt, exp in MULTIFILE:
            jobs.append(("public", "multifile", tid, prompt, None, lambda r, e=exp: safe(verify_exact_answer, r["content"], e)))
        for tid, prompt, check in INSTRUCTION:
            jobs.append(("public", "instruction", tid, prompt, None, _fmt(check)))
        for t in LONG:
            jobs.append(("private", "longctx", t.task_id, build_needle_prompt(t), None,
                         lambda r, t=t: safe(verify_exact_answer, r["content"], t.needle_value)))
        for t in MULTILINGUAL_TASKS:
            jobs.append(("private", "multilingual", t.task_id, t.prompt, None,
                         lambda r, t=t: safe(verify_contains_all, r["content"], t.required_terms)))
    if "public" in sets:
        for tid, prob in humaneval_tasks():
            jobs.append(("public", "humaneval", tid, "Complete the following Python function. Return the complete "
                         "function (with its imports) in one ```python code block.\n\n```python\n" + prob["prompt"] + "```",
                         None, lambda r, p=prob: safe(check_humaneval, r["content"], p)))
        for tid, q, ans in gsm8k_tasks():
            jobs.append(("public", "gsm8k", tid, q + "\n\nSolve it, then end with `FINAL_ANSWER: <number>`.", None,
                         lambda r, a=ans: safe(exact, r["content"], a)))
        for tid, prompt, check in MULTI_TOOL_TASKS:
            jobs.append(("public", "tool", tid, prompt, MULTI_TOOL, lambda r, c=check: check_multi(r, c)))
        for tid, prompt, exp in MULTIFILE:
            jobs.append(("public", "multifile", tid, prompt, None, lambda r, e=exp: safe(exact, r["content"], e)))
        for tid, prompt, check in INSTRUCTION:
            jobs.append(("public", "instruction", tid, prompt, None, _fmt(check)))
        for tid, prompt, check in ML_EXTRA:
            jobs.append(("public", "multilingual", tid, prompt, None, _fmt(check)))
        for tid, n, key, val in PUBLIC_LONG:
            jobs.append(("public", "longctx", tid, public_needle_prompt(n, key, val), None,
                         lambda r, v=val: safe(exact, r["content"], v)))
    return jobs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--sets", default="public")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    cfg = resolve(a.config)
    jobs = jobs_for(set(a.sets.split(",")))
    out_dir = Path(a.out) if a.out else RESULTS / time.strftime("%Y-%m-%d") / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%H%M%S")
    path = out_dir / f"quality_{a.config}_{stamp}.jsonl"
    priv_dir = V2 / "private" / "results" / time.strftime("%Y-%m-%d")   # git-ignored
    priv_dir.mkdir(parents=True, exist_ok=True)
    ppath = priv_dir / f"quality_{a.config}_{stamp}.jsonl"
    mem = work_dir() / "mem" / f"quality_{a.config}_{stamp}.jsonl"
    mem.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f, open(ppath, "w") as pf, MemWatch(mem, lambda: server_pids(cfg["port"])) as mw:
        f.write(json.dumps({"meta": True, "config": a.config, "engine": cfg["engine"], "track": cfg["track"],
                            "version": engine_version(cfg), "sets": a.sets, "reps": a.reps,
                            "sampling": {"temperature": 1.0, "top_p": 0.95, "top_k": 20}, "reasoning_effort": "low",
                            "started": time.strftime("%FT%T%z")}) + "\n")
        for rep in range(a.reps):
            for vis, cat, tid, prompt, tools, verify in jobs:
                r = ask(cfg, prompt, 7000 + rep, tools)
                ok, score, detail = (False, 0.0, f"request error: {r['error']}") if r["error"] and not (
                    r["content"] or r["tool_calls"]) else verify(r)
                u = r.get("usage") or {}
                rec = {"config": a.config, "visibility": vis, "category": cat, "task": tid, "rep": rep, "pass": bool(ok),
                       "detail": str(detail)[:400], "finish_reason": r["finish_reason"], "error": r["error"],
                       "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"),
                       "t_total_s": round(r["t_total"], 2), "reasoning_chars": len(r["reasoning"]),
                       "loop_suspect": loop_suspect(r["reasoning"] + "\n" + r["content"]),
                       "content": r["content"][:4000] if vis == "public" else None,
                       "tool_calls": r["tool_calls"] if vis == "public" else None}
                if vis == "public":
                    f.write(json.dumps(rec) + "\n")
                    f.flush()
                else:  # private item: full record stays local; nothing about it goes to the public file
                    pf.write(json.dumps(rec) + "\n")
                    pf.flush()
                print(f"{a.config} rep{rep} {cat:<12} {tid:<24} {'PASS' if ok else 'FAIL'} {rec['t_total_s']}s "
                      f"ct={rec['completion_tokens']}{' LOOP' if rec['loop_suspect'] else ''} "
                      f"{'' if ok else str(detail)[:80]}", flush=True)
        f.write(json.dumps({"memory": True, **mw.summary()}) + "\n")
    if ppath.stat().st_size == 0:
        ppath.unlink()
    print("WROTE", path, "| private:", ppath if ppath.exists() else "none")


if __name__ == "__main__":
    main()
