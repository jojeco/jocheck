"""Google Drive sync via rclone. Optional — works only if rclone is installed and configured."""

import subprocess
import os
from pathlib import Path


REMOTE_NAME = "gdrive"          # rclone remote name
REMOTE_PATH = "JoCheck"         # folder in GDrive root


def rclone_available() -> bool:
    try:
        r = subprocess.run(["rclone", "version"], capture_output=True, timeout=5)
        return r.returncode == 0
    except Exception:
        return False


def gdrive_configured() -> bool:
    try:
        r = subprocess.run(["rclone", "listremotes"], capture_output=True, text=True, timeout=5)
        return REMOTE_NAME + ":" in r.stdout
    except Exception:
        return False


def sync_to_gdrive(data_dir: str) -> tuple[bool, str]:
    """
    Sync ~/.jocheck (DB + reports) to Google Drive.
    Returns (success: bool, message: str).
    """
    if not rclone_available():
        return False, "rclone not installed. Run: curl https://rclone.org/install.sh | sudo bash"

    if not gdrive_configured():
        return False, (
            f"rclone remote '{REMOTE_NAME}' not configured.\n"
            f"Run: rclone config\n"
            f"Create a new remote named '{REMOTE_NAME}' of type 'drive'."
        )

    dest = f"{REMOTE_NAME}:{REMOTE_PATH}"
    try:
        r = subprocess.run(
            ["rclone", "sync", data_dir, dest, "--progress", "--transfers=4"],
            capture_output=True, text=True, timeout=120
        )
        if r.returncode == 0:
            return True, f"Synced to {dest}"
        else:
            return False, f"rclone error: {r.stderr.strip()[:200]}"
    except subprocess.TimeoutExpired:
        return False, "Sync timed out after 2 minutes"
    except Exception as e:
        return False, str(e)


def sync_from_gdrive(data_dir: str) -> tuple[bool, str]:
    """Download from GDrive → local (for restoring on a new machine)."""
    if not rclone_available() or not gdrive_configured():
        return False, "rclone not installed or not configured"

    src = f"{REMOTE_NAME}:{REMOTE_PATH}"
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run(
            ["rclone", "sync", src, data_dir, "--progress", "--transfers=4"],
            capture_output=True, text=True, timeout=120
        )
        if r.returncode == 0:
            return True, f"Downloaded from {src}"
        else:
            return False, f"rclone error: {r.stderr.strip()[:200]}"
    except Exception as e:
        return False, str(e)
