# JoCheck

A desktop tool for checking a PC and keeping its history. Run the tests, see what passes, export a report, and compare with earlier visits of the same machine.

Built for Ubuntu live USB sessions: boot a customer's PC from a stick, run JoCheck, keep the report.

## What it checks

| Test | What it looks at |
|---|---|
| System info | model, CPU, memory, graphics; also identifies the machine for its history |
| CPU | cores, clock speed and a short benchmark |
| Memory | installed and free memory, plus a small allocation test |
| Graphics | NVIDIA details through `nvidia-smi`, basic details for others |
| Storage | SMART health through `smartctl` and write speed |
| Fans and temperatures | readings from `lm-sensors` |
| Ports | USB, PCIe, display outputs and audio devices |
| Network | interfaces and internet connection |

Each test ends as PASS, WARN or FAIL. Results are stored in `~/.jocheck/jocheck.db`; reports can be saved as Markdown, text or PDF.

## Install and run

```bash
git clone https://github.com/jojeco/jocheck.git
cd jocheck
./install.sh        # Debian or Ubuntu; uses apt and sudo
python3 main.py
```

Optional: with [rclone](https://rclone.org) set up, results can be copied to Google Drive.

## Limits

- Made for Debian and Ubuntu. The hardware checks rely on Linux tools.
- Drive health and the machine ID use `sudo`. If it cannot run, drive health is not reported.
- The memory test is a quick check, not a replacement for MemTest86.

## Built with

Python, CustomTkinter, SQLite, psutil and ReportLab.
