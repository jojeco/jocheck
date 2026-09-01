import subprocess
import platform
import psutil
import json
import datetime
import re
import hashlib
from typing import Dict, Any


def _run(cmd: list, timeout=5) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def _get_machine_id() -> str:
    uid = _run(["sudo", "dmidecode", "-s", "system-uuid"])
    if uid and len(uid) > 10:
        return uid
    try:
        with open("/etc/machine-id") as f:
            mid = f.read().strip()
            if mid:
                return mid
    except Exception:
        pass
    # Fallback: hash of CPU + hostname
    raw = platform.processor() + platform.node()
    return "fallback-" + hashlib.md5(raw.encode()).hexdigest()[:12]


def _get_gpu_name() -> str:
    # NVIDIA first
    out = _run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"])
    if out:
        return out.split("\n")[0].strip()
    # lspci fallback
    out = _run(["lspci"])
    if out:
        for line in out.splitlines():
            if "VGA" in line or "3D controller" in line or "Display" in line:
                # "00:02.0 VGA compatible controller: Intel Corporation ..."
                parts = line.split(":", 2)
                if len(parts) >= 3:
                    return parts[2].strip()
    return "Unknown GPU"


def get_system_info() -> Dict[str, Any]:
    cpu_freq = psutil.cpu_freq()
    mem = psutil.virtual_memory()
    disks = [p for p in psutil.disk_partitions() if not p.device.startswith("loop")]

    return {
        "machine_id": _get_machine_id(),
        "hostname": platform.node(),
        "cpu_model": platform.processor() or _run(["grep", "-m1", "model name", "/proc/cpuinfo"]) or "Unknown CPU",
        "cpu_cores": psutil.cpu_count(logical=False) or 1,
        "cpu_threads": psutil.cpu_count(logical=True) or 1,
        "cpu_freq_mhz": round(cpu_freq.current, 1) if cpu_freq else None,
        "ram_gb": round(mem.total / (1024 ** 3), 1),
        "gpu_name": _get_gpu_name(),
        "disk_count": len(disks),
        "os_name": f"{platform.system()} {platform.version().split()[0] if platform.version() else ''}".strip(),
        "kernel": platform.release(),
        "timestamp": datetime.datetime.now().isoformat(),
    }


if __name__ == "__main__":
    print(json.dumps(get_system_info(), indent=2))
