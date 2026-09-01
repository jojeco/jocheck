import subprocess
import psutil
import json
import os
import time
import tempfile
from typing import Dict, Any, List


def _run(cmd: list, timeout=30) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def _get_smart(device: str) -> Dict[str, Any]:
    out = _run(["sudo", "smartctl", "-A", "-H", device], timeout=15)
    if not out:
        return {"available": False}

    result = {"available": True, "raw": out}

    # Overall health
    health_out = _run(["sudo", "smartctl", "-H", device], timeout=10) or ""
    result["health_ok"] = "PASSED" in health_out or "OK" in health_out

    # Key attributes
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 10:
            continue
        attr_name = parts[1] if len(parts) > 1 else ""
        raw_val = parts[-1] if parts else ""
        if "Reallocated_Sector" in attr_name:
            result["reallocated_sectors"] = int(raw_val) if raw_val.isdigit() else None
        if "Power_On_Hours" in attr_name:
            result["power_on_hours"] = int(raw_val) if raw_val.isdigit() else None
        if "Temperature_Celsius" in attr_name or "Airflow_Temperature" in attr_name:
            result["temp_c"] = int(raw_val) if raw_val.isdigit() else None

    return result


def _seq_write_speed(path: str, size_mb=64) -> float:
    """Returns sequential write speed in MB/s."""
    fpath = os.path.join(path, ".jocheck_bench_tmp")
    data = b"X" * (1024 * 1024)
    try:
        t0 = time.perf_counter()
        with open(fpath, "wb") as f:
            for _ in range(size_mb):
                f.write(data)
            f.flush()
            os.fsync(f.fileno())
        elapsed = time.perf_counter() - t0
        return round(size_mb / elapsed, 1) if elapsed > 0 else 0
    except Exception:
        return 0
    finally:
        try:
            os.remove(fpath)
        except Exception:
            pass


def run_storage_diagnostics() -> Dict[str, Any]:
    partitions = [p for p in psutil.disk_partitions() if not p.device.startswith("loop")]
    disks = []
    overall_status = "PASS"
    all_notes = []

    # Get unique physical devices (sda, sdb, nvme0n1, etc.)
    seen_devs = set()
    for part in partitions:
        dev = part.device
        # Normalize to physical device (strip partition number)
        base = dev.rstrip("0123456789")
        if base.endswith("p"):
            base = base[:-1]  # nvme0n1p1 -> nvme0n1
        if base not in seen_devs:
            seen_devs.add(base)

    disk_entries = []
    for dev in sorted(seen_devs):
        entry = {"device": dev}
        smart = _get_smart(dev)
        entry["smart"] = smart

        if smart.get("available"):
            if not smart.get("health_ok", True):
                overall_status = "FAIL"
                all_notes.append(f"{dev}: SMART health FAILED")
            realloc = smart.get("reallocated_sectors")
            if realloc and realloc > 0:
                overall_status = "WARN" if overall_status == "PASS" else overall_status
                all_notes.append(f"{dev}: {realloc} reallocated sectors")
            temp = smart.get("temp_c")
            if temp and temp > 60:
                overall_status = "WARN" if overall_status == "PASS" else overall_status
                all_notes.append(f"{dev}: temp {temp}°C (high)")

        disk_entries.append(entry)

    # Partition usage
    part_usage = []
    writable_mount = None
    for part in partitions:
        try:
            usage = psutil.disk_usage(part.mountpoint)
            pct = usage.percent
            entry = {
                "device": part.device,
                "mountpoint": part.mountpoint,
                "total_gb": round(usage.total / (1024 ** 3), 1),
                "used_gb": round(usage.used / (1024 ** 3), 1),
                "free_gb": round(usage.free / (1024 ** 3), 1),
                "used_percent": pct,
            }
            if pct > 95:
                overall_status = "FAIL"
                all_notes.append(f"{part.mountpoint}: disk {pct}% full")
            elif pct > 80:
                overall_status = "WARN" if overall_status == "PASS" else overall_status
                all_notes.append(f"{part.mountpoint}: disk {pct}% full")
            part_usage.append(entry)
            # Pick a writable mount for speed test
            if writable_mount is None and os.access(part.mountpoint, os.W_OK):
                writable_mount = part.mountpoint
        except Exception:
            pass

    # Speed test on first writable partition
    write_speed = None
    if writable_mount:
        write_speed = _seq_write_speed(writable_mount)

    # Score: based on write speed (100MB/s = score 100, 500MB/s = 500, NVMe ~2000)
    score = min(500, int(write_speed)) if write_speed else 0

    if not all_notes:
        all_notes.append("No issues detected")

    return {
        "physical_disks": disk_entries,
        "partitions": part_usage,
        "write_speed_mbps": write_speed,
        "score": score,
        "status": overall_status,
        "notes": all_notes,
    }


if __name__ == "__main__":
    print(json.dumps(run_storage_diagnostics(), indent=2))
