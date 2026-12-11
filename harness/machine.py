"""Capture hardware/OS metadata so results from different M-series Macs can be compared and submitted.

Writes v2/results/<date>/machine.json. No serial numbers, host names, user names or paths are recorded.
usage: python harness/machine.py
"""
from __future__ import annotations

import json
import platform
import re
import subprocess
import time
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent


def sh(*cmd) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def sysctl(name):
    return sh("sysctl", "-n", name)


def main():
    hw = json.loads(sh("system_profiler", "SPHardwareDataType", "SPDisplaysDataType", "-json") or "{}")
    h = (hw.get("SPHardwareDataType") or [{}])[0]
    g = (hw.get("SPDisplaysDataType") or [{}])[0]
    pmset = sh("pmset", "-g", "batt")
    therm = sh("pmset", "-g", "therm")
    m = {
        "schema": "asl-bench-v2/machine/1",
        "captured": time.strftime("%FT%T%z"),
        "model_identifier": h.get("machine_model"),
        "model_name": h.get("machine_name"),
        "chip": h.get("chip_type") or sysctl("machdep.cpu.brand_string"),
        "cpu_cores": {"total": int(sysctl("hw.ncpu") or 0),
                      "perf_levels": {sysctl(f"hw.perflevel{i}.name"): int(sysctl(f"hw.perflevel{i}.logicalcpu") or 0)
                                      for i in range(3) if sysctl(f"hw.perflevel{i}.name")}},
        "gpu_cores": g.get("sppci_cores"),
        "memory_gb": round(int(sysctl("hw.memsize") or 0) / 2**30),
        "iogpu_wired_limit_mb": int(sysctl("iogpu.wired_limit_mb") or 0) or "default",
        "macos": platform.mac_ver()[0], "macos_build": sh("sw_vers", "-buildVersion"),
        "power_source": "AC" if "AC Power" in pmset else ("battery" if pmset else None),
        "low_power_mode": "lowpowermode 1" in sh("pmset", "-g").lower(),
        "thermal_warning": bool(re.search(r"warning level", therm, re.I)) and "No thermal warning" not in therm,
        "form_factor_note": "Mac Studio has active cooling; MacBook results may throttle on long runs",
    }
    out = V2 / "results" / time.strftime("%Y-%m-%d")
    out.mkdir(parents=True, exist_ok=True)
    (out / "machine.json").write_text(json.dumps(m, indent=1))
    print(json.dumps(m, indent=1))


if __name__ == "__main__":
    main()
