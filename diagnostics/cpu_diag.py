import psutil
import json
import time
import multiprocessing
from typing import Dict, Any


def _bench_worker(iterations: int) -> int:
    count = 0
    deadline = time.perf_counter() + 3.0
    while time.perf_counter() < deadline:
        sum(x * x for x in range(10000))
        count += 1
    return count


def _run_bench(workers: int) -> int:
    with multiprocessing.Pool(workers) as pool:
        results = pool.map(_bench_worker, [1] * workers)
    return sum(results)


def run_cpu_diagnostics() -> Dict[str, Any]:
    cores = psutil.cpu_count(logical=False) or 1
    threads = psutil.cpu_count(logical=True) or 1
    freq = psutil.cpu_freq()

    # Temps
    temp_c = None
    try:
        temps = psutil.sensors_temperatures()
        for key in ("coretemp", "k10temp", "cpu_thermal", "acpitz"):
            if key in temps and temps[key]:
                temp_c = max(e.current for e in temps[key])
                break
        if temp_c is None and temps:
            first = next(iter(temps.values()))
            if first:
                temp_c = first[0].current
    except Exception:
        pass

    # Benchmark: single core then multi-core
    single = _bench_worker(1)
    multi = _run_bench(cores)

    # Normalize: a modern mid-range core doing ~3 GHz gets ~600-900 iters in 3s
    # Score = iterations, higher is better. Cap display at 9999.
    single_score = min(9999, single * 10)
    multi_score = min(9999, multi * 10 // cores)  # per-core normalized

    notes = []
    status = "PASS"

    if temp_c is not None:
        if temp_c > 95:
            status = "FAIL"
            notes.append(f"CPU temp critical: {temp_c:.0f}°C")
        elif temp_c > 80:
            status = "WARN"
            notes.append(f"CPU temp high: {temp_c:.0f}°C")

    usage = psutil.cpu_percent(interval=1)
    if usage > 95:
        status = "WARN" if status == "PASS" else status
        notes.append(f"CPU usage very high at rest: {usage}%")

    if not notes:
        notes.append("No issues detected")

    return {
        "cores": cores,
        "threads": threads,
        "freq_mhz": round(freq.current, 1) if freq else None,
        "freq_max_mhz": round(freq.max, 1) if freq else None,
        "temp_c": round(temp_c, 1) if temp_c is not None else None,
        "usage_percent": usage,
        "single_core_score": single_score,
        "multi_core_score": multi * 10,
        "score": single_score,
        "status": status,
        "notes": notes,
    }


if __name__ == "__main__":
    print(json.dumps(run_cpu_diagnostics(), indent=2))
