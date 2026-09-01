#!/bin/bash
# JoCheck installer — run once per fresh Ubuntu session
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "=== JoCheck Setup ==="

# System packages
NEED_APT=()
dpkg -s smartmontools &>/dev/null 2>&1 || NEED_APT+=(smartmontools)
dpkg -s python3-psutil &>/dev/null 2>&1 || NEED_APT+=(python3-psutil)
dpkg -s pciutils &>/dev/null 2>&1 || NEED_APT+=(pciutils)
dpkg -s usbutils &>/dev/null 2>&1 || NEED_APT+=(usbutils)
dpkg -s lm-sensors &>/dev/null 2>&1 || NEED_APT+=(lm-sensors)

if [ ${#NEED_APT[@]} -gt 0 ]; then
  echo "Installing: ${NEED_APT[*]}"
  sudo apt-get install -y -q "${NEED_APT[@]}"
fi

# Python packages — handle Debian's externally-managed env
install_py() {
  python3 -c "import $1" 2>/dev/null && return 0
  # Try apt first
  sudo apt-get install -y -q "python3-$1" 2>/dev/null && return 0
  # Fall back to pip with break-system flag
  python3 -m pip install -q --break-system-packages "$2" 2>/dev/null && return 0
  return 1
}

install_py customtkinter customtkinter || echo "WARN: customtkinter not installed — GUI won't launch. Run: sudo pip install customtkinter --break-system-packages"
install_py reportlab reportlab || echo "WARN: reportlab not installed — PDF export disabled"

echo ""
echo "Setup complete."
echo "Launch with:  python3 $SCRIPT_DIR/main.py"
echo "Or:           $SCRIPT_DIR/jocheck"
echo ""
echo "Headless test: python3 $SCRIPT_DIR/diagnostics/system_info.py"
