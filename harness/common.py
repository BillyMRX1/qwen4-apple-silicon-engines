"""Shared helpers for the V2 engine benchmark: a streaming OpenAI-compatible client that records
client-observed timing, server-metric scrapers, and a macOS memory/GPU sampler.

Standard library only, so it can run from any engine's Python environment without touching it.
Machine-specific paths and API keys never live in this repository: they come from
`v2/configs/local.toml` (git-ignored) or environment variables, and keys are never logged.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
CONFIGS = V2 / "configs"
RESULTS = V2 / "results"


def load_local() -> dict:
    """Machine-local settings (paths to weights, work dir). Never committed."""
    p = Path(os.environ.get("BENCH_V2_LOCAL", CONFIGS / "local.toml"))
    return tomllib.loads(p.read_text()) if p.exists() else {}


def work_dir() -> Path:
    """Where raw artifacts too large or too private for git go (server logs, transcripts)."""
    d = Path(os.path.expanduser(load_local().get("paths", {}).get("work_dir", "~/.cache/asl-bench-v2")))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _req(url, body=None, key=None, timeout=600, method=None):
    data = None if body is None else json.dumps(body).encode()
    r = urllib.request.Request(url, data=data, method=method or ("POST" if body is not None else "GET"))
    r.add_header("Content-Type", "application/json")
    if key:
        r.add_header("Authorization", f"Bearer {key}")
    return urllib.request.urlopen(r, timeout=timeout)


def get_json(url, key=None, timeout=10):
    with _req(url, key=key, timeout=timeout) as f:
        return json.loads(f.read())


def get_text(url, key=None, timeout=10):
    with _req(url, key=key, timeout=timeout) as f:
        return f.read().decode()


def stream_chat(base, body, key=None, timeout=1800, abort_after_s=None):
    """POST a streaming chat completion and return client-observed timing plus content.

    Timing is measured on the client (never taken from the server):
      t_first: first reasoning/content/tool delta after the request was sent (TTFT, includes HTTP + prefill)
      t_last:  last such delta. Decode rate = (deltas-derived token count - 1) / (t_last - t_first),
               computed by the caller from `usage.completion_tokens`.
    """
    body = dict(body, stream=True, stream_options={"include_usage": True})
    t0 = time.perf_counter()
    out = {"content": "", "reasoning": "", "tool_calls": {}, "usage": None, "timings": None,
           "finish_reason": None, "t_first": None, "t_last": None, "n_deltas": 0, "error": None,
           "aborted": False, "server_extra": {}}
    try:
        resp = _req(f"{base}/v1/chat/completions", body, key, timeout)
    except urllib.error.HTTPError as e:
        out["error"] = f"HTTP {e.code}: {e.read()[:500].decode(errors='replace')}"
        out["t_total"] = time.perf_counter() - t0
        out["tool_calls"] = []
        return out
    except Exception as e:  # noqa: BLE001
        out["error"] = repr(e)
        out["t_total"] = time.perf_counter() - t0
        out["tool_calls"] = []
        return out
    try:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                ev = json.loads(payload)
            except json.JSONDecodeError:
                out["error"] = f"bad SSE json: {payload[:200]}"
                continue
            if ev.get("error"):
                out["error"] = json.dumps(ev["error"])[:500]
            if ev.get("usage"):
                out["usage"] = ev["usage"]
            if ev.get("timings"):  # llama.cpp server-reported timings
                out["timings"] = ev["timings"]
            for k in ("x_metrics", "metrics", "stats"):  # other engines' server-reported stats, kept verbatim
                if isinstance(ev.get(k), dict):
                    out["server_extra"][k] = ev[k]
            for ch in ev.get("choices") or []:
                d = ch.get("delta") or {}
                got = False
                for k in ("reasoning_content", "reasoning"):
                    if d.get(k):
                        out["reasoning"] += d[k]
                        got = True
                if d.get("content"):
                    out["content"] += d["content"]
                    got = True
                for tc in d.get("tool_calls") or []:
                    i = tc.get("index", 0)
                    slot = out["tool_calls"].setdefault(i, {"id": None, "type": "function",
                                                             "function": {"name": "", "arguments": ""}})
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["function"]["name"] += fn["name"]
                    if fn.get("arguments"):
                        slot["function"]["arguments"] += fn["arguments"]
                    got = True
                if got:
                    now = time.perf_counter()
                    out["n_deltas"] += 1
                    if out["t_first"] is None:
                        out["t_first"] = now - t0
                    out["t_last"] = now - t0
                if ch.get("finish_reason"):
                    out["finish_reason"] = ch["finish_reason"]
            if abort_after_s is not None and out["t_first"] is not None and \
                    time.perf_counter() - t0 > abort_after_s:
                out["aborted"] = True
                break
    except Exception as e:  # noqa: BLE001
        out["error"] = repr(e)
    finally:
        resp.close()
    out["t_total"] = time.perf_counter() - t0
    out["tool_calls"] = [out["tool_calls"][k] for k in sorted(out["tool_calls"])]
    return out


def prometheus(base, key=None, pattern=r"draft|accept|cache|prefix|token|request|spec"):
    """Scrape a Prometheus /metrics endpoint (Splash, llama.cpp --metrics) into a flat dict."""
    try:
        txt = get_text(f"{base}/metrics", key)
    except Exception:  # noqa: BLE001
        return {}
    keep = {}
    for line in txt.splitlines():
        if line.startswith("#"):
            continue
        m = re.match(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})?\s+([0-9.eE+-]+|NaN)$", line)
        if m and re.search(pattern, m.group(1)):
            try:
                keep[m.group(1) + (m.group(2) or "")] = float(m.group(3))
            except ValueError:
                pass
    return keep


# ------------------------------------------------------------------ memory sampler

def _vm_stat():
    txt = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
    page = int(re.search(r"page size of (\d+)", txt).group(1))
    vals = {}
    for line in txt.splitlines()[1:]:
        m = re.match(r'^"?([^":]+)"?:\s+(\d+)', line)
        if m:
            vals[m.group(1).strip()] = int(m.group(2))
    gb = lambda k: round(vals.get(k, 0) * page / 2**30, 2)  # noqa: E731
    return {"free_gb": gb("Pages free"), "active_gb": gb("Pages active"),
            "inactive_gb": gb("Pages inactive"), "wired_gb": gb("Pages wired down"),
            "compressor_gb": gb("Pages occupied by compressor"),
            "file_backed_gb": gb("File-backed pages"), "anon_gb": gb("Anonymous pages"),
            "swapins": vals.get("Swapins", 0), "swapouts": vals.get("Swapouts", 0),
            "pageouts": vals.get("Pageouts", 0)}


def memory_snapshot(pids=()):
    s = _vm_stat()
    sw = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True).stdout
    m = re.search(r"used = ([0-9.]+)M", sw)
    s["swap_used_gb"] = round(float(m.group(1)) / 1024, 2) if m else None
    lvl = subprocess.run(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"],
                         capture_output=True, text=True).stdout.strip()
    s["pressure_level"] = {"1": "normal", "2": "warn", "4": "critical"}.get(lvl, lvl)
    io = subprocess.run(["ioreg", "-r", "-d", "1", "-c", "IOAccelerator"], capture_output=True, text=True).stdout
    g = re.search(r'"Device Utilization %"=(\d+)', io)
    s["gpu_util_pct"] = int(g.group(1)) if g else None
    a = re.search(r'"In use system memory"=(\d+)', io)
    s["gpu_inuse_sys_gb"] = round(int(a.group(1)) / 2**30, 2) if a else None
    rss = cpu = 0.0
    for pid in pids:
        r = subprocess.run(["ps", "-o", "rss=,%cpu=", "-p", str(pid)], capture_output=True, text=True).stdout.split()
        if len(r) == 2:
            rss += int(r[0]) if r[0].isdigit() else 0
            cpu += float(r[1])
    s["server_rss_gb"] = round(rss / 2**20, 2)
    s["server_cpu_pct"] = round(cpu, 1)
    s["t"] = time.time()
    return s


class MemWatch:
    """1 Hz background sampler writing JSONL; summary() gives peaks and deltas."""

    def __init__(self, path: Path, pids_fn=lambda: (), interval=1.0):
        self.path, self.pids_fn, self.interval = path, pids_fn, interval
        self.samples, self._stop = [], threading.Event()
        self._th = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        with open(self.path, "a") as f:
            while not self._stop.is_set():
                try:
                    s = memory_snapshot(self.pids_fn())
                    self.samples.append(s)
                    f.write(json.dumps(s) + "\n")
                    f.flush()
                except Exception:  # noqa: BLE001
                    pass
                self._stop.wait(self.interval)

    def __enter__(self):
        self._th.start()
        return self

    def __exit__(self, *a):
        self._stop.set()
        self._th.join(timeout=10)

    def summary(self):
        if not self.samples:
            return {}
        f, l = self.samples[0], self.samples[-1]
        gpu = [s["gpu_util_pct"] for s in self.samples if s.get("gpu_util_pct") is not None]
        cpu = [s["server_cpu_pct"] for s in self.samples if s.get("server_cpu_pct") is not None]
        return {
            "n_samples": len(self.samples),
            "peak_wired_gb": max(s["wired_gb"] for s in self.samples),
            "peak_server_rss_gb": max(s["server_rss_gb"] for s in self.samples),
            "peak_gpu_inuse_sys_gb": max((s["gpu_inuse_sys_gb"] or 0) for s in self.samples),
            "peak_compressor_gb": max(s["compressor_gb"] for s in self.samples),
            "min_free_gb": min(s["free_gb"] for s in self.samples),
            "swap_used_gb_start": f["swap_used_gb"], "swap_used_gb_end": l["swap_used_gb"],
            "swapins_delta": l["swapins"] - f["swapins"], "swapouts_delta": l["swapouts"] - f["swapouts"],
            "pageouts_delta": l["pageouts"] - f["pageouts"],
            "pressure_levels": sorted({s["pressure_level"] for s in self.samples}),
            "gpu_util_mean_pct": round(sum(gpu) / len(gpu), 1) if gpu else None,
            "server_cpu_mean_pct": round(sum(cpu) / len(cpu), 1) if cpu else None,
        }


def pids_on_port(port):
    out = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


def descendants(pid):
    out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout
    kids = [int(x) for x in out.split()]
    res = list(kids)
    for k in kids:
        res += descendants(k)
    return res


def server_pids(port):
    ps = pids_on_port(port)
    allp = list(ps)
    for p in ps:
        allp += descendants(p)
    return sorted(set(allp))


def wait_http_ok(url, timeout=600, key=None, proc=None, auth_grace=60):
    """Poll `url` until HTTP 200. Always sends the key (harmless when unused).
    Fails fast when the engine process exits, or when the server answers but keeps refusing the key
    (401/403 for longer than `auth_grace` seconds), instead of waiting out the whole timeout."""
    t0, first_auth_reject = time.time(), None
    while time.time() - t0 < timeout:
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"engine process exited with code {proc.returncode} before becoming healthy")
        try:
            with _req(url, key=key, timeout=5) as r:
                if r.status == 200:
                    return time.time() - t0
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                first_auth_reject = first_auth_reject or time.time()
                if time.time() - first_auth_reject > auth_grace:
                    raise RuntimeError(f"{url} answers HTTP {e.code} with the configured key for {auth_grace}s "
                                       f"(wrong key or health endpoint auth)")
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.5)
    raise TimeoutError(f"{url} not ready after {timeout}s")


def sanitize(text: str) -> str:
    """Strip the local home directory from anything that may be published."""
    home = str(Path.home())
    return text.replace(home, "~")
