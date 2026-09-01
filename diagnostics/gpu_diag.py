import subprocess
import json
from typing import Dict, Any


def _run(cmd: list, timeout=10) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def _nvidia_info() -> Dict[str, Any] | None:
    out = _run([
        "nvidia-smi",
        "--query-gpu=name,temperature.gpu,utilization.gpu,memory.total,memory.used,memory.free,power.draw,clocks.gr",
        "--format=csv,noheader,nounits"
    ])
    if not out:
        return None

    parts = [p.strip() for p in out.split(",")]
    if len(parts) < 8:
        return None

    try:
        temp = int(parts[1]) if parts[1].isdigit() else None
        util = int(parts[2]) if parts[2].isdigit() else None
        mem_total = int(parts[3]) if parts[3].isdigit() else None
        mem_used = int(parts[4]) if parts[4].isdigit() else None
        mem_free = int(parts[5]) if parts[5].isdigit() else None
        power = float(parts[6]) if parts[6] not in ("N/A", "") else None
        clock = int(parts[7]) if parts[7].isdigit() else None

        notes = []
        status = "PASS"
        if temp is not None:
            if temp > 90:
                status = "FAIL"
                notes.append(f"GPU temp critical: {temp}°C")
            elif temp > 80:
                status = "WARN"
                notes.append(f"GPU temp high: {temp}°C")

        if mem_total and mem_used:
            mem_pct = round(mem_used / mem_total * 100, 1)
            if mem_pct > 95:
                status = "WARN" if status == "PASS" else status
                notes.append(f"GPU VRAM {mem_pct}% used")

        if not notes:
            notes.append("No issues detected")

        score = (mem_total or 0) // 10  # rough score: 8GB VRAM = 800

        return {
            "type": "nvidia",
            "name": parts[0],
            "temp_c": temp,
            "utilization_percent": util,
            "vram_total_mb": mem_total,
            "vram_used_mb": mem_used,
            "vram_free_mb": mem_free,
            "power_w": power,
            "clock_mhz": clock,
            "score": score,
            "status": status,
            "notes": notes,
        }
    except Exception:
        return None


def _generic_gpu_info() -> Dict[str, Any]:
    # Try lspci for GPU name at minimum
    out = _run(["lspci"])
    gpu_name = "Unknown GPU"
    if out:
        for line in out.splitlines():
            if any(k in line for k in ("VGA", "3D controller", "Display controller")):
                parts = line.split(":", 2)
                if len(parts) >= 3:
                    gpu_name = parts[2].strip()
                break

    return {
        "type": "generic",
        "name": gpu_name,
        "temp_c": None,
        "utilization_percent": None,
        "vram_total_mb": None,
        "score": 0,
        "status": "PASS",
        "notes": ["nvidia-smi not available; limited GPU data"],
    }


def run_gpu_diagnostics() -> Dict[str, Any]:
    nvidia = _nvidia_info()
    if nvidia:
        return nvidia
    return _generic_gpu_info()


if __name__ == "__main__":
    print(json.dumps(run_gpu_diagnostics(), indent=2))
