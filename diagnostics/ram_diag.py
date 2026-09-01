import psutil
import json
import time
import multiprocessing
from typing import Dict, Any


def _stress_alloc(mb: int) -> bool:
    try:
        _ = bytearray(mb * 1024 * 1024)
        return True
    except MemoryError:
        return False


def run_ram_diagnostics() -> Dict[str, Any]:
    mem = psutil.virtual_memory()
    swap = psutil.swap_memory()

    total_gb = round(mem.total / (1024 ** 3), 1)
    available_gb = round(mem.available / (1024 ** 3), 1)
    used_pct = mem.percent

    notes = []
    status = "PASS"

    if used_pct > 90:
        status = "FAIL"
        notes.append(f"RAM critically full: {used_pct}% used")
    elif used_pct > 75:
        status = "WARN"
        notes.append(f"RAM usage high: {used_pct}%")

    if total_gb < 4:
        if status == "PASS":
            status = "WARN"
        notes.append(f"Low total RAM: {total_gb}GB")

    # Quick allocation test — try to alloc 512MB
    alloc_ok = _stress_alloc(512)
    if not alloc_ok:
        status = "FAIL"
        notes.append("Failed to allocate 512MB test block")

    # Bandwidth estimate: write and read 64MB array, time it
    size = 64 * 1024 * 1024
    t0 = time.perf_counter()
    buf = bytearray(size)
    for i in range(0, size, 4096):
        buf[i] = i & 0xFF
    t1 = time.perf_counter()
    elapsed = t1 - t0
    bandwidth_gbps = round((size / elapsed) / (1024 ** 3), 2) if elapsed > 0 else 0

    if not notes:
        notes.append("No issues detected")

    return {
        "total_gb": total_gb,
        "available_gb": available_gb,
        "used_percent": used_pct,
        "swap_total_gb": round(swap.total / (1024 ** 3), 1),
        "swap_used_percent": swap.percent,
        "alloc_test_passed": alloc_ok,
        "bandwidth_gbps": bandwidth_gbps,
        "score": min(100, int(bandwidth_gbps * 10)),
        "status": status,
        "notes": notes,
    }


if __name__ == "__main__":
    print(json.dumps(run_ram_diagnostics(), indent=2))
