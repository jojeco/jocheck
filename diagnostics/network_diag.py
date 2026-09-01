import psutil
import socket
import time
import json
from typing import Dict, Any, List


def _check_internet(host="8.8.8.8", port=53, timeout=2.0) -> tuple[bool, float | None]:
    try:
        t0 = time.perf_counter()
        s = socket.create_connection((host, port), timeout=timeout)
        s.close()
        latency = round((time.perf_counter() - t0) * 1000, 1)
        return True, latency
    except Exception:
        return False, None


def run_network_diagnostics() -> Dict[str, Any]:
    addrs = psutil.net_if_addrs()
    stats = psutil.net_if_stats()

    interfaces = []
    for name, addr_list in addrs.items():
        if name == "lo":
            continue
        st = stats.get(name)
        ip = None
        mac = None
        for a in addr_list:
            if a.family == socket.AF_INET and not ip:
                ip = a.address
            if a.family == psutil.AF_LINK and not mac:
                mac = a.address
        is_up = st.isup if st else False
        speed = st.speed if st else 0
        interfaces.append({
            "name": name,
            "ip": ip,
            "mac": mac,
            "speed_mbps": speed if speed > 0 else None,
            "is_up": is_up,
        })

    active = [i for i in interfaces if i["is_up"] and i["ip"]]
    internet, latency = _check_internet()

    notes = []
    status = "PASS"

    if not interfaces:
        status = "FAIL"
        notes.append("No network interfaces found")
    elif not active:
        status = "WARN"
        notes.append("No active interfaces with an IP address")
    elif not internet:
        notes.append("No internet connectivity (offline mode)")
    else:
        notes.append(f"Internet reachable, latency {latency}ms")

    if not notes:
        notes.append("No issues detected")

    score = 100
    if not active:
        score = 20
    elif not internet:
        score = 70

    return {
        "interfaces": interfaces,
        "active_interfaces": len(active),
        "internet": internet,
        "latency_ms": latency,
        "score": score,
        "status": status,
        "notes": notes,
    }


if __name__ == "__main__":
    print(json.dumps(run_network_diagnostics(), indent=2))
