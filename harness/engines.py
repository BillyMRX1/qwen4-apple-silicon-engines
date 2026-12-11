"""Start and stop one benchmark engine configuration from v2/configs/engines.toml.

Each engine runs in its own process group, so stopping it removes every child process.
An engine is only started when its port is free and no other large model is resident
(callers are responsible for stopping production servers first).

usage:
  python -m harness.engines start CONFIG   # prints JSON {pid, port, base, load_s, key_file}
  python -m harness.engines stop CONFIG
  python -m harness.engines show CONFIG    # resolved argv (paths sanitized)
"""
from __future__ import annotations

import json
import os
import secrets
import signal
import subprocess
import sys
import time
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CONFIGS, get_json, load_local, pids_on_port, sanitize, server_pids, wait_http_ok, work_dir  # noqa: E402


def registry() -> dict:
    return tomllib.loads((CONFIGS / "engines.toml").read_text())


def resolve(name: str) -> dict:
    reg = registry()
    if name not in reg["engines"]:
        raise SystemExit(f"unknown config {name}; known: {', '.join(reg['engines'])}")
    cfg = dict(reg["engines"][name])
    cfg.setdefault("model_id", reg["defaults"]["model_id"])
    cfg.setdefault("ctx", reg["defaults"]["ctx"])
    cfg["name"] = name
    w = work_dir()
    state = w / "state" / name
    state.mkdir(parents=True, exist_ok=True)
    key_file = state / "api.key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(24) + "\n")
        key_file.chmod(0o600)
    vars_ = dict(load_local().get("vars", {}))
    vars_.update({"PORT": str(cfg["port"]), "CTX": str(cfg["ctx"]), "KEY_FILE": str(key_file), "WORK": str(w)})

    def fill(s: str) -> str:
        for k, v in vars_.items():
            s = s.replace("{" + k + "}", os.path.expanduser(str(v)))
        if "{" in s and "}" in s and s.index("{") < s.index("}"):
            raise SystemExit(f"{name}: unresolved placeholder in {sanitize(s)} (add it to configs/local.toml)")
        return s

    cfg["key"] = key_file.read_text().strip()
    cfg["argv"] = [cfg["key"] if a == "@KEY" else fill(a) for a in cfg["argv"]]
    if "version_cmd" in cfg:
        cfg["version_cmd"] = [fill(a) for a in cfg["version_cmd"]]
    cfg["env"] = {k: fill(str(v)) for k, v in (cfg.get("env") or {}).items()}
    mid = state / "model_id"
    if cfg["model_id"] == "auto" and mid.exists():
        cfg["model_id"] = mid.read_text().strip()
    cfg["base"] = f"http://127.0.0.1:{cfg['port']}"
    cfg["state_dir"] = state
    cfg["key_file"] = key_file
    cfg["log"] = w / "logs" / f"{name}.log"
    cfg["log"].parent.mkdir(parents=True, exist_ok=True)
    cfg["vars"] = vars_
    return cfg


def engine_version(cfg) -> str:
    try:
        out = subprocess.run(cfg["version_cmd"], capture_output=True, text=True, timeout=60,
                             env={**os.environ, **cfg.get("env", {})})
        return sanitize((out.stdout + out.stderr).strip())[:400]
    except Exception as e:  # noqa: BLE001
        return f"unknown ({e!r})"


def _setup(cfg):
    """Engine-specific one-time preparation inside the isolated work dir (never in $HOME)."""
    kind = cfg.get("setup")
    if kind == "tokspur":
        env = {**os.environ, **cfg["env"]}
        tok, state_root = cfg["argv"][0], cfg["argv"][cfg["argv"].index("--state-root") + 1]
        base = [tok, "--model", "qwen4", "--state-root", state_root]
        Path(state_root).mkdir(parents=True, exist_ok=True)
        if not (Path(state_root) / ".adopted-q4k").exists():   # verify the HF-cache files in place (no copy)
            r = subprocess.run(base + ["adopt", "--target", os.path.expanduser(cfg["vars"]["Q4K_GGUF_DIR"]),
                                       "--dflash2-dir", os.path.expanduser(cfg["vars"]["TOKSPUR_DRAFT_DIR"])],
                               capture_output=True, text=True, env=env, timeout=3600)
            (cfg["state_dir"] / "adopt.log").write_text(r.stdout + r.stderr)
            if r.returncode != 0:
                raise SystemExit(f"tokspur adopt failed: {sanitize(r.stderr[-400:])}")
            (Path(state_root) / ".adopted-q4k").write_text(time.strftime("%FT%T"))
        subprocess.run(base + ["configure", "--port", str(cfg["port"])], capture_output=True, text=True, env=env, timeout=120)
        k = subprocess.run(base + ["key"], capture_output=True, text=True, env=env, timeout=60).stdout.strip().splitlines()
        if k:
            cfg["key"] = k[-1].strip()
            cfg["key_file"].write_text(cfg["key"] + "\n")
        return
    if kind == "omlx_dflash2_mlx4":
        models = Path(cfg["vars"]["WORK"]) / "omlx" / "models4"
        models.mkdir(parents=True, exist_ok=True)
        link = models / cfg["model_id"]
        if not link.exists():
            link.symlink_to(os.path.expanduser(cfg["vars"]["MLX4_DIR"]))
        base = Path(cfg["argv"][cfg["argv"].index("--base-path") + 1])
        base.mkdir(parents=True, exist_ok=True)
        (base / "model_settings.json").write_text(json.dumps({"version": 3, "models": {cfg["model_id"]: {
            "dflash_enabled": True, "trust_remote_code": True,
            "dflash_draft_model": os.path.expanduser(cfg["vars"]["RADIXARK_DRAFT_DIR"])}}}, indent=2))
        return
    if kind in ("omlx_dflash2", "omlx_nospec"):
        models = Path(cfg["vars"]["WORK"]) / "omlx" / "models"
        models.mkdir(parents=True, exist_ok=True)
        link = models / cfg["model_id"]
        if not link.exists():
            link.symlink_to(os.path.expanduser(cfg["vars"]["OQ8E_DIR"]))
        base = Path(cfg["argv"][cfg["argv"].index("--base-path") + 1])
        base.mkdir(parents=True, exist_ok=True)
        ms = base / "model_settings.json"
        # trust_remote_code: the checkpoint ships Qwen4 tokenizer/encoder code (reviewed: stdlib, transformers,
        # tiktoken and tokenizers only; no network, subprocess or eval).
        setting = {"dflash_enabled": kind == "omlx_dflash2", "trust_remote_code": True}
        if kind == "omlx_dflash2":
            setting["dflash_draft_model"] = os.path.expanduser(cfg["vars"]["RADIXARK_DRAFT_DIR"])
        cur = json.loads(ms.read_text()) if ms.exists() else {"version": 3}
        cur.setdefault("version", 3)
        cur.setdefault("models", {})[cfg["model_id"]] = {**cur.get("models", {}).get(cfg["model_id"], {}), **setting}
        ms.write_text(json.dumps(cur, indent=2))


def start(name: str, timeout: int = 600) -> dict:
    cfg = resolve(name)
    if pids_on_port(cfg["port"]):
        raise SystemExit(f"port {cfg['port']} already in use")
    _setup(cfg)
    env = dict(os.environ)
    env.update({"HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "TOKSPUR_ANALYTICS": "0"})
    env.update(cfg.get("env", {}))
    if cfg.get("key_env"):
        env[cfg["key_env"]] = cfg["key"]
    t0 = time.time()
    with open(cfg["log"], "ab") as log:
        log.write(f"\n===== start {name} {time.strftime('%F %T')}\n".encode())
        p = subprocess.Popen(cfg["argv"], stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             env=env, cwd=cfg["state_dir"], start_new_session=True)
    (cfg["state_dir"] / "pgid").write_text(str(p.pid))
    timeout = int(cfg.get("startup_timeout", timeout))
    try:
        wait_http_ok(cfg["base"] + cfg["health"], timeout=timeout, key=cfg["key"], proc=p)
    except (TimeoutError, RuntimeError) as e:
        stop(name)
        raise SystemExit(f"{name}: not healthy: {e}; see {sanitize(str(cfg['log']))}")
    if p.poll() is not None:
        raise SystemExit(f"{name}: launcher exited with {p.returncode}")
    load_s = round(time.time() - t0, 2)
    if registry()["engines"][name].get("model_id", "") == "auto":
        try:
            ids = [m.get("id") for m in get_json(cfg["base"] + "/v1/models", cfg["key"]).get("data", [])]
            if ids:
                (cfg["state_dir"] / "model_id").write_text(ids[0])
        except Exception:  # noqa: BLE001
            pass
    return {"config": name, "pid": p.pid, "port": cfg["port"], "base": cfg["base"], "load_s": load_s}


def stop(name: str, grace: int = 60) -> bool:
    cfg = resolve(name)
    pg_file = cfg["state_dir"] / "pgid"
    targets = set(server_pids(cfg["port"]))
    if pg_file.exists():
        pg = int(pg_file.read_text())
        try:
            os.killpg(pg, signal.SIGINT)
        except (ProcessLookupError, PermissionError):
            pass
    for pid in targets:
        try:
            os.kill(pid, signal.SIGINT)
        except (ProcessLookupError, PermissionError):
            pass
    deadline = time.time() + grace
    while time.time() < deadline:
        alive = [p for p in targets if _alive(p)]
        pg_alive = pg_file.exists() and _group_alive(int(pg_file.read_text()))
        if not alive and not pg_alive and not pids_on_port(cfg["port"]):
            pg_file.unlink(missing_ok=True)
            return True
        time.sleep(0.5)
    for p in targets:
        try:
            os.kill(p, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if pg_file.exists():
        try:
            os.killpg(int(pg_file.read_text()), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        pg_file.unlink(missing_ok=True)
    time.sleep(2)
    return not pids_on_port(cfg["port"])


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def _group_alive(pg):
    try:
        os.killpg(pg, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


if __name__ == "__main__":
    cmd, name = sys.argv[1], sys.argv[2]
    if cmd == "start":
        print(json.dumps(start(name)))
    elif cmd == "stop":
        print(json.dumps({"config": name, "stopped": stop(name)}))
    elif cmd == "show":
        c = resolve(name)
        print(sanitize(" ".join(a if a != c["key"] else "<key>" for a in c["argv"])))
        print("version:", engine_version(c))
    else:
        raise SystemExit(__doc__)
