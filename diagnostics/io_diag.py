import subprocess
import os
import json
from typing import Dict, Any, List


def _run(cmd: list, timeout=5, env=None) -> str | None:
    try:
        e = dict(os.environ)
        if env:
            e.update(env)
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=e)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None


def _usb_devices() -> List[Dict]:
    out = _run(["lsusb"])
    if not out:
        return []
    devices = []
    for line in out.splitlines():
        # "Bus 001 Device 002: ID 8087:0024 Intel Corp. Integrated Rate Matching Hub"
        parts = line.split(":", 2)
        name = parts[2].strip() if len(parts) >= 3 else line
        # Extract speed class from ID if possible (rough heuristic)
        devices.append({"name": name, "raw": line})
    return devices


def _pcie_devices() -> List[Dict]:
    out = _run(["lspci"])
    if not out:
        return []
    devices = []
    for line in out.splitlines():
        # "00:02.0 VGA compatible controller: Intel Corporation ..."
        parts = line.split(":", 2)
        if len(parts) < 3:
            continue
        slot = parts[0].strip()
        dev_type = parts[1].strip()
        dev_name = parts[2].strip()
        # Categorize
        category = "Other"
        lt = (dev_type + " " + dev_name).lower()
        if any(k in lt for k in ("vga", "3d controller", "display controller")):
            category = "GPU"
        elif any(k in lt for k in ("ethernet", "network", "wi-fi", "wireless", "wlan")):
            category = "Network"
        elif "audio" in lt or "sound" in lt or "multimedia" in lt:
            category = "Audio"
        elif "usb" in lt:
            category = "USB Controller"
        elif "nvme" in lt or "sata" in lt or "storage" in lt or "raid" in lt:
            category = "Storage"
        elif "pci bridge" in lt or "host bridge" in lt or "isa bridge" in lt:
            category = "Chipset"
        devices.append({
            "slot": slot,
            "type": dev_type,
            "name": dev_name,
            "category": category,
        })
    return devices


def _display_outputs() -> List[Dict]:
    # Try xrandr — may fail if no DISPLAY
    out = _run(["xrandr", "--query"], timeout=5, env={"DISPLAY": ":0"})
    if not out:
        out = _run(["xrandr", "--query"], timeout=5)
    if not out:
        return []
    outputs = []
    current_output = None
    for line in out.splitlines():
        if line and not line.startswith(" ") and not line.startswith("\t"):
            parts = line.split()
            if len(parts) >= 2:
                name = parts[0]
                connected = parts[1] == "connected"
                res = None
                if connected and len(parts) > 2:
                    # "eDP-1 connected 1920x1080+0+0 ..."
                    for p in parts[2:]:
                        if "x" in p and "+" in p:
                            res = p.split("+")[0]
                            break
                current_output = {"name": name, "connected": connected, "resolution": res}
                outputs.append(current_output)
    return outputs


def _audio_devices() -> List[Dict]:
    out = _run(["aplay", "-l"])
    if not out:
        return []
    devices = []
    for line in out.splitlines():
        if line.startswith("card"):
            parts = line.split(":", 2)
            if len(parts) >= 3:
                devices.append({
                    "name": parts[2].strip().split("[")[0].strip(),
                    "raw": line.strip(),
                })
    return devices


def run_io_diagnostics() -> Dict[str, Any]:
    usb = _usb_devices()
    pcie = _pcie_devices()
    displays = _display_outputs()
    audio = _audio_devices()

    notes = []
    status = "PASS"

    connected_displays = [d for d in displays if d["connected"]]
    if displays and not connected_displays:
        status = "WARN"
        notes.append("No displays detected as connected")

    if not usb:
        notes.append("lsusb not available — install usbutils")
    if not pcie:
        notes.append("lspci not available — install pciutils")
    if not notes:
        notes.append("No issues detected")

    return {
        "usb_devices": usb,
        "usb_count": len(usb),
        "pcie_devices": pcie,
        "display_outputs": displays,
        "connected_displays": len(connected_displays),
        "audio_devices": audio,
        "score": 100,
        "status": status,
        "notes": notes,
    }


if __name__ == "__main__":
    print(json.dumps(run_io_diagnostics(), indent=2))
