import subprocess
import psutil
import json
from typing import Dict, Any, List


def _run(cmd: list, timeout=5) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def run_fans_diagnostics() -> Dict[str, Any]:
    fans = []
    temp_sensors = []
    notes = []
    status = "PASS"

    # Fan RPMs via psutil
    try:
        fan_data = psutil.sensors_fans()
        for chip, entries in (fan_data or {}).items():
            for e in entries:
                fans.append({
                    "name": f"{chip}/{e.label or 'fan'}",
                    "rpm": e.current,
                    "status": "STOPPED" if e.current == 0 else "OK",
                })
    except (AttributeError, Exception):
        pass

    # lm-sensors JSON fallback for fans and temps
    sensors_json = _run(["sensors", "-j"])
    if sensors_json:
        try:
            import json as _json
            data = _json.loads(sensors_json)
            for chip, readings in data.items():
                for key, vals in readings.items():
                    if isinstance(vals, dict):
                        for subkey, val in vals.items():
                            if "fan" in subkey.lower() and isinstance(val, (int, float)):
                                if not any(f["name"].endswith(key) for f in fans):
                                    fans.append({"name": f"{chip}/{key}", "rpm": int(val),
                                                 "status": "STOPPED" if val == 0 else "OK"})
                            if "temp" in subkey.lower() and isinstance(val, (int, float)):
                                temp_sensors.append({"name": f"{chip}/{key}", "temp_c": round(val, 1),
                                                     "high_c": None, "critical_c": None})
        except Exception:
            pass

    # Temperature sensors via psutil
    try:
        temp_data = psutil.sensors_temperatures()
        for chip, entries in (temp_data or {}).items():
            for e in entries:
                temp_sensors.append({
                    "name": f"{chip}/{e.label or 'temp'}",
                    "temp_c": round(e.current, 1),
                    "high_c": round(e.high, 1) if e.high else None,
                    "critical_c": round(e.critical, 1) if e.critical else None,
                })
                if e.critical and e.current >= e.critical:
                    status = "FAIL"
                    notes.append(f"CRITICAL temp: {e.label or chip} at {e.current:.0f}°C")
                elif e.high and e.current >= e.high * 0.85:
                    status = "WARN" if status == "PASS" else status
                    notes.append(f"High temp: {e.label or chip} at {e.current:.0f}°C")
    except (AttributeError, Exception):
        pass

    # Flag stopped fans (if others are spinning, a 0-RPM fan is suspicious)
    spinning = [f for f in fans if f["rpm"] > 0]
    stopped = [f for f in fans if f["rpm"] == 0]
    if stopped and spinning:
        status = "WARN" if status == "PASS" else status
        for f in stopped:
            notes.append(f"Fan stopped: {f['name']}")

    if not fans:
        notes.append("No fan sensors detected (may need lm-sensors: sudo apt install lm-sensors)")
    if not temp_sensors:
        notes.append("No temperature sensors detected")
    if not notes:
        notes.append("No issues detected")

    # Score: deduct for stopped fans and high temps
    score = 100
    score -= len(stopped) * 20
    score -= sum(1 for t in temp_sensors if t["high_c"] and t["temp_c"] >= t["high_c"] * 0.85) * 10
    score = max(0, score)

    return {
        "fans": fans,
        "temp_sensors": temp_sensors,
        "fan_count": len(fans),
        "stopped_fans": len(stopped),
        "score": score,
        "status": status,
        "notes": notes,
    }


if __name__ == "__main__":
    print(json.dumps(run_fans_diagnostics(), indent=2))
