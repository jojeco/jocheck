# JoCheck Code Review & Quality Audit

**Target Repository:** `https://github.com/jojeco/jocheck.git`  
**Review Scope:** Full repository review covering `database/db.py`, `main.py`, `diagnostics/*.py`, `reports/generator.py`, `sync.py`, and supporting setup scripts.  
**Review Focus:** Concurrency & Threading Safety, Database Integrity & SQLite Session Lifecycle, Subprocess & Exception Handling, Resource Leaks, Security & Input Sanitization, and PDF/Report Generation.

---

## Executive Summary

JoCheck is structured as a clean, responsive desktop diagnostic tool built with `customtkinter`, `psutil`, `sqlite3`, and `reportlab`. However, having been developed rapidly under time pressure, several critical issues exist across threading boundaries, database concurrency, platform-specific hardware parsing, and subprocess management:

1. **Threading & GUI Safety:** Direct access to `tkinter.BooleanVar` from worker threads in `_exec_all()`, coupled with dangling widget references when navigating the GUI during diagnostic runs, causes runtime `_tkinter.TclError` crashes.
2. **Database Concurrency:** Sharing a single un-synchronized `sqlite3.Connection` (`check_same_thread=False`) across concurrent background threads and the GUI thread causes transaction collisions (`cannot start a transaction within a transaction`), cursor corruption, and potential database lockup. In addition, single test executions never close their sessions (`finished_at` remains `NULL`).
3. **Subprocess & Platform Fragility:** Subprocess calls to `smartctl` and `dmidecode` run `sudo` without `-n` (non-interactive), hanging indefinitely on systems without passwordless sudo. Snap/Flatpak loop devices are incorrectly filtered, causing mass spurious SMART calls against loop mounts.
4. **Hardware Parsing Edge Cases:** Missing null-checks on `psutil.cpu_freq().max` crash the CPU diagnostic on VMs/containers; `sensors -j` treats temperature threshold limits (`temp1_crit`, `temp1_max`) as current temperatures; and `nvidia-smi` parser crashes on laptop GPUs reporting `[Not Supported]` power draw.
5. **Security & Data Safety:** Automatic `os.system("pip install ...")` runs in an unpinned shell environment at module import; predictable temporary files are created on mount roots without symlink protection; and report export filenames use only day-level granularity, silently overwriting earlier runs on the same date. (Note: SQL injection risk was verified and found mitigated via parameterized queries).

---

## Finding Classification & Index

| Severity | Count | Primary Impact |
|:---|:---:|:---|
| **CRITICAL** | 8 | Application crashes, segfaults/Tcl errors, DB corruption, recursive subprocess spawning, shell execution |
| **MODERATE** | 13 | Session lifecycle leaks, report overwriting, bad sensor parsing, UI hangs on sudo, false positive warnings |
| **MINOR** | 7 | Missing DB indexes, unclosed connections, benchmark inaccuracies, dead code, cosmetic formatting |

---

## 1. Critical Issues

### CRIT-01: Thread Safety Violation — Direct `BooleanVar.get()` Call from Worker Thread
- **File & Lines:** `main.py:281`
- **Component:** `main.py` (`_exec_all`)
- **Description:** `_exec_all()` runs inside a background worker thread (`threading.Thread(target=self._exec_all, daemon=True)`). At line 281, it evaluates:
  ```python
  if not self._test_vars.get(name, tk.BooleanVar(value=True)).get():
  ```
  `tkinter.BooleanVar.get()` calls the underlying Tcl/Tk C-API (`global_getvar`). In Tkinter / CustomTkinter, calling `Variable` methods from a non-GUI thread is not thread-safe. Depending on the OS and Python build, this causes random `RuntimeError: Calling Tcl from different apartment`, race conditions in the Tcl interpreter, or hard segfaults.
- **Remedy:** Read all checkbox states on the main thread inside `_run_all()` before spawning the background worker thread, passing the selected test names dictionary or list as an argument into `_exec_all(selected_tests)`.

---

### CRIT-02: Dangling Widget References & `TclError` When Switching Views During Test Execution
- **File & Lines:** `main.py:118-120`, `main.py:202-214`, `main.py:242-243`, `main.py:256-263`, `main.py:285-300`
- **Component:** `main.py` (`_clear_content`, `_append_result`, `_set_test_status`)
- **Description:** When the user clicks "Machine History" or "Run Diagnostics" while a test is executing, `_show_history()` or `_show_run()` invokes `_clear_content()`, which calls `w.destroy()` on all children of `self._content`—including `self._results_text` and `self._test_status_labels`.
  When the background worker thread later calls `_set_test_status()` or `_append_result()`, the queued `self.after(0, ...)` callbacks execute `self._results_text.insert(...)` or `lbl.configure(...)` on destroyed widget handles. This triggers unhandled `_tkinter.TclError: invalid command name ".!ctkframe2..."` exceptions and loses test output.
- **Remedy:** 
  1. Check if the target widget exists (`winfo_exists()`) before configuring/inserting.
  2. Maintain a separate in-memory session log buffer so state updates are decoupled from ephemeral view widgets.
  3. Disable sidebar navigation buttons while `self._running` is `True`.

---

### CRIT-03: Single Shared SQLite Connection Across Concurrent Threads Without Mutex
- **File & Lines:** `database/db.py:12-14`, `main.py:72, 126, 238, 255, 273, 293, 302, 351, 397-398`
- **Component:** `database/db.py` (`JoCheckDB.__init__`)
- **Description:** `JoCheckDB` initializes a single connection with `check_same_thread=False`. In `main.py`, multiple threads access `self.db` concurrently:
  - Machine detection thread (`_detect_machine`) calling `upsert_machine()`
  - Test runner worker thread (`_exec_test` / `_exec_all`) calling `start_session()`, `save_result()`, `end_session()`
  - GUI main thread calling `get_all_machines()`, `get_machine_history()`, `get_session()`, `rename_machine()`
  
  SQLite connections in Python do not synchronize cursor allocation or transaction states across threads. Under concurrent read/write load, this produces `sqlite3.OperationalError: cannot start a transaction within a transaction`, `sqlite3.ProgrammingError: Recursive use of cursors not allowed`, and database locks.
- **Remedy:** Protect all database operations behind a `threading.Lock()` inside `JoCheckDB`, or open a dedicated short-lived SQLite connection per thread / operation using a context manager.

---

### CRIT-04: Fatal `TypeError` Crash on CPU Frequency Detection in VMs and Containers
- **File & Lines:** `diagnostics/cpu_diag.py:74-75`
- **Component:** `diagnostics/cpu_diag.py` (`run_cpu_diagnostics`)
- **Description:** On virtual machines (Proxmox VMs/LXCs, KVM, WSL2) or cloud instances without exposed cpufreq kernel modules, `psutil.cpu_freq()` returns a namedtuple `scpufreq(current=..., min=0.0, max=0.0)` or `max=None`. Lines 74–75 execute:
  ```python
  "freq_mhz": round(freq.current, 1) if freq else None,
  "freq_max_mhz": round(freq.max, 1) if freq else None,
  ```
  Because `freq` is a valid namedtuple (truthy), but `freq.max` is `None`, Python calls `round(None, 1)`, raising `TypeError: type NoneType doesn't define __round__ method`. This causes the entire CPU diagnostic module to crash with `FAIL`.
- **Remedy:** Add explicit checks for `None`:
  ```python
  "freq_mhz": round(freq.current, 1) if freq and freq.current is not None else None,
  "freq_max_mhz": round(freq.max, 1) if freq and freq.max is not None else None,
  ```

---

### CRIT-05: Snap Loop Mount Filter Failure Causing Spurious SMART Calls and Hangs
- **File & Lines:** `diagnostics/storage_diag.py:69, 78-84, 88`, `diagnostics/system_info.py:55`
- **Component:** `diagnostics/storage_diag.py`, `diagnostics/system_info.py`
- **Description:** Line 69 attempts to exclude loopback filesystems using:
  ```python
  partitions = [p for p in psutil.disk_partitions() if not p.device.startswith("loop")]
  ```
  However, `p.device` returns paths like `/dev/loop0`, `/dev/loop1`, etc. (which start with `"/dev/loop"`, NOT `"loop"`). The condition is always `True`.
  On Ubuntu systems where Snap packages are installed (creating 15–30 loop mounts):
  1. Every loop mount is treated as a physical disk.
  2. Line 79 strips numbers, normalizing `/dev/loop0` to `/dev/loop`.
  3. Line 88 invokes `sudo smartctl -A -H /dev/loop` for every single snap device.
  4. Each call either times out or fails, causing massive latency and freezing the storage diagnostic.
- **Remedy:** Update partition filtering to check:
  ```python
  [p for p in psutil.disk_partitions(all=False) if not p.device.startswith("/dev/loop") and not p.device.startswith("loop")]
  ```

---

### CRIT-06: Unhandled Exceptions in PDF Generation Crashing Application Flow
- **File & Lines:** `reports/generator.py:123-131, 207-208, 236-240`, `main.py:333-335, 454-456`
- **Component:** `reports/generator.py` (`generate_pdf`, `save_reports`)
- **Description:** In `generate_pdf()`, the `try...except ImportError` block only guards the `import` statements at the beginning of the function. The document build pipeline:
  ```python
  doc = SimpleDocTemplate(...)
  ...
  doc.build(story)
  return True
  ```
  is completely unhandled. If ReportLab encounters a `LayoutError` (e.g. text cell overflow, page height exceeded, table constraint failure) or a `PermissionError` writing to `output_path`, it throws an uncaught exception. `save_reports()` crashes, bringing down the GUI save handler and presenting no error feedback to the user.
- **Remedy:** Wrap the entire body of `generate_pdf()` in `try...except Exception as e` and return `(False, str(e))` so callers can log the specific error.

---

### CRIT-07: Unsafe Multiprocessing Pool Spawning Inside Background GUI Worker Thread
- **File & Lines:** `diagnostics/cpu_diag.py:17-20`
- **Component:** `diagnostics/cpu_diag.py` (`_run_bench`)
- **Description:** `_run_bench()` creates `multiprocessing.Pool(workers)` inside a daemon worker thread spawned by CustomTkinter.
  1. On platforms using `spawn` process start methods (Windows, macOS, Python 3.14+), spawning a `multiprocessing.Pool` requires `multiprocessing.freeze_support()` and guards under `if __name__ == '__main__':` in the main entrypoint. Without this, child processes re-import `main.py` and launch recursive GUI windows until system resources are exhausted.
  2. If the user closes the main window while the CPU benchmark is running, child pool processes can become orphaned zombie processes.
- **Remedy:** Replace `multiprocessing.Pool` with `concurrent.futures.ProcessPoolExecutor` managed cleanly, or use a CPU stress loop with `threading` / C-extension arithmetic that does not require spawning process trees from a background GUI thread.

---

### CRIT-08: Security — Unsanitized Shell Command Execution on Import Error
- **File & Lines:** `main.py:16-20`
- **Component:** `main.py` (top-level import block)
- **Description:** 
  ```python
  except ImportError:
      print("Installing customtkinter...")
      os.system("pip install customtkinter --quiet")
      import customtkinter as ctk
  ```
  `os.system` invokes a subshell with an unpinned `pip` command. If run in an environment where PATH contains untrusted binaries, this allows arbitrary command execution. Furthermore, running package managers at module import time violates PEP 668 on modern Linux systems (triggering `externally-managed-environment` errors) and causes unpredictable startup freezes.
- **Remedy:** Remove automated `os.system` installations from Python source code. Rely on `requirements.txt` or `install.sh` and fail gracefully with a clean stderr message if dependencies are missing.

---

## 2. Moderate Issues

### MOD-01: Single Test Executions Never Close Database Sessions
- **File & Lines:** `main.py:237-241, 264-266`
- **Component:** `main.py` (`_exec_test`)
- **Description:** When running an individual diagnostic test (via the card's "Run" button), `_exec_test()` initializes a session via `self.db.start_session(...)` if `self._session_id` is `None`. However, unlike `_exec_all()` (which calls `self.db.end_session(self._session_id)` at line 302), `_exec_test()` never calls `end_session()`. As a result, individual test runs leave `finished_at` permanently `NULL` in the `sessions` table.
- **Remedy:** Call `self.db.end_session(self._session_id)` in `_exec_test()` or manage single-test sessions consistently.

---

### MOD-02: Exported Reports Silently Overwrite Prior Sessions on Same Date
- **File & Lines:** `reports/generator.py:219-221`
- **Component:** `reports/generator.py` (`save_reports`)
- **Description:** The filename base for exported reports is generated as:
  ```python
  date_str = (session.get("started_at", "")[:10] or datetime.date.today().isoformat())
  base = f"{hostname}_{date_str}"
  ```
  Because `date_str` is truncated to 10 characters (`YYYY-MM-DD`), exporting multiple diagnostic sessions for the same machine on the same day generates identical filenames (`hostname_2026-09-01.md`, `.txt`, `.pdf`), silently overwriting previously exported reports without warning.
- **Remedy:** Format the filename with timestamp and session ID (e.g. `f"{hostname}_{date_str}_{session.get('id', '0')}"` where `date_str` is `YYYYMMDD_HHMMSS`).

---

### MOD-03: `nvidia-smi` Multi-GPU and `[Not Supported]` Field Parsing Crash
- **File & Lines:** `diagnostics/gpu_diag.py:23, 33`
- **Component:** `diagnostics/gpu_diag.py` (`_nvidia_info`)
- **Description:** 
  1. `out.split(",")` does not split lines first. On multi-GPU systems, `nvidia-smi` outputs multiple CSV lines, corrupting `parts` array alignment.
  2. Line 33: `power = float(parts[6]) if parts[6] not in ("N/A", "") else None` will crash with `ValueError: could not convert string to float: '[Not Supported]'` on GPUs (such as laptop NVIDIA GTX/RTX models) where power draw is not queryable.
  3. The resulting exception causes `_nvidia_info()` to return `None`, abandoning all valid NVIDIA metrics (VRAM, temps, clocks) and falling back to generic mode.
- **Remedy:** Split lines first (`out.splitlines()[0].split(",")`) and use a helper function to safely parse floats/ints.

---

### MOD-04: `sensors -j` Incorrect Nested Parsing & Duplicate Temperature Sensors
- **File & Lines:** `diagnostics/fans_diag.py:40-52, 54-72`
- **Component:** `diagnostics/fans_diag.py` (`run_fans_diagnostics`)
- **Description:** 
  1. In `sensors -j` output, sensor objects contain multiple keys: `temp1_input` (current temp), `temp1_max` (high threshold), and `temp1_crit` (critical threshold). The loop checks `if "temp" in subkey.lower()` and appends EVERY subkey as a separate temperature reading! This records critical threshold temperatures (e.g. 100°C) as actual current operating temperatures.
  2. Lines 54–72 subsequently query `psutil.sensors_temperatures()` and append all sensors again, duplicating all entries in `temp_sensors` and doubling the penalties applied in the health score calculation.
- **Remedy:** Filter `sensors -j` to only match `_input` keys (or `sensors_fans` / `sensors_temperatures` from `psutil` directly), preventing duplication.

---

### MOD-05: False Positive Warning on Zero-RPM GPU and Chassis Fans
- **File & Lines:** `diagnostics/fans_diag.py:74-81, 91`
- **Component:** `diagnostics/fans_diag.py` (`run_fans_diagnostics`)
- **Description:** Lines 77–81 flag a `WARN` status if any fan is spinning while another is at 0 RPM (`if stopped and spinning:`), and deducts 20 points per stopped fan (line 91). On modern PCs, graphics cards and smart case fan controllers feature Zero-RPM idle modes where fans remain at 0 RPM until component temperatures cross 50–60°C. JoCheck flags these healthy systems as faulty.
- **Remedy:** Only flag stopped fans as `WARN` if associated temperature sensors exceed normal idle thresholds (e.g. > 55°C).

---

### MOD-06: Raw Python Objects Dumped Into Detailed Markdown Reports
- **File & Lines:** `reports/generator.py:62-71`
- **Component:** `reports/generator.py` (`generate_markdown`)
- **Description:** When rendering detailed test outputs in `generate_markdown()`, the loop outputs:
  ```python
  lines.append(f"- **{k.replace('_', ' ').title()}:** {v}")
  ```
  For structured diagnostic results (`physical_disks`, `partitions`, `temp_sensors`, `interfaces`, `usb_devices`), `v` is a raw Python list of dictionaries. The generated Markdown contains unformatted Python string representations (e.g. `[{'device': '/dev/sda', 'smart': {'available': True...}}]`) instead of structured tables or readable text.
- **Remedy:** Format complex nested collections as nested markdown bullet points or tables.

---

### MOD-07: Table Cell Text Clipping and Overflow in ReportLab PDFs
- **File & Lines:** `reports/generator.py:150-167, 175-199`
- **Component:** `reports/generator.py` (`generate_pdf`)
- **Description:** In ReportLab `Table` objects, passing plain strings (e.g. in `info_data` and `result_data`) disables word wrapping. Long strings (such as verbose SMART warnings, long CPU model names, or interface lists) do not wrap, causing text to clip or bleed off the right margin of the generated PDF page.
- **Remedy:** Wrap all text strings in `Paragraph(text, style)` objects inside the table cells.

---

### MOD-08: Subprocess Calls to `sudo` Without Non-Interactive (`-n`) Flag
- **File & Lines:** `diagnostics/storage_diag.py:19, 26`, `diagnostics/system_info.py:20`
- **Component:** `storage_diag.py`, `system_info.py`
- **Description:** Subprocesses invoke `["sudo", "smartctl", ...]` and `["sudo", "dmidecode", ...]`. If the user has not configured passwordless sudo for these commands in `/etc/sudoers`, `sudo` attempts to read a password from standard input. Because `subprocess.run(..., capture_output=True)` has no TTY/stdin, `sudo` blocks until the 15-second subprocess timeout expires. In storage diagnostics with multiple disks, this causes 25+ seconds of GUI freezes per disk.
- **Remedy:** Use `sudo -n` (non-interactive). If passwordless access is not permitted, `sudo -n` exits immediately with code 1 instead of hanging.

---

### MOD-09: NVMe SMART Attributes Ignored by ATA-Specific Line Parser
- **File & Lines:** `diagnostics/storage_diag.py:30-43`
- **Component:** `diagnostics/storage_diag.py` (`_get_smart`)
- **Description:** `_get_smart()` parses SMART attributes by splitting whitespace into 10+ columns (`Reallocated_Sector`, `Power_On_Hours`, `Temperature_Celsius`). This column layout is unique to ATA/SATA drives. NVMe SSDs use a completely different SMART log structure (`smartctl -A /dev/nvme0` outputs `Temperature: 35 Celsius`, `Available Spare: 100%`, `Percentage Used: 0%`). As a result, `reallocated_sectors`, `temp_c`, and `power_on_hours` always evaluate to `None` on all NVMe drives.
- **Remedy:** Parse `smartctl --json=c` or implement a dual-mode parser that detects NVMe vs ATA SMART schemas.

---

### MOD-10: NVMe Physical Device Normalization Strips Valid Disk Index
- **File & Lines:** `diagnostics/storage_diag.py:79-82`
- **Component:** `diagnostics/storage_diag.py` (`run_storage_diagnostics`)
- **Description:** To normalize partition names to base disks, the code uses:
  ```python
  base = dev.rstrip("0123456789")
  if base.endswith("p"):
      base = base[:-1]  # nvme0n1p1 -> nvme0n1
  ```
  If a disk partition is mounted directly without sub-partitions or named `/dev/nvme0n1`, `dev.rstrip("0123456789")` strips the `1`, producing `/dev/nvme0n`. Because `/dev/nvme0n` does not end with `p`, it is left as `/dev/nvme0n`, which is an invalid device path.
- **Remedy:** Use regex pattern matching: `re.sub(r'p\d+$', '', dev)` for NVMe/eMMC and `re.sub(r'\d+$', '', dev)` for `sdX`/`hdX` devices.

---

### MOD-11: SQLite Foreign Key Constraints Are Disabled by Default
- **File & Lines:** `database/db.py:12-14, 37, 47`
- **Component:** `database/db.py` (`JoCheckDB._init_schema`)
- **Description:** The schema defines foreign keys (`FOREIGN KEY (machine_id) REFERENCES machines(machine_id)` and `FOREIGN KEY (session_id) REFERENCES sessions(id)`). However, SQLite disables foreign key constraint enforcement by default on every new connection unless explicitly enabled via `PRAGMA foreign_keys = ON;`.
- **Remedy:** Execute `self._conn.execute("PRAGMA foreign_keys = ON;")` immediately after opening the connection in `__init__`.

---

### MOD-12: Unparsed Grep Prefix in Linux CPU Model Name
- **File & Lines:** `diagnostics/system_info.py:60`
- **Component:** `diagnostics/system_info.py` (`get_system_info`)
- **Description:** On Linux, `platform.processor()` returns an empty string, triggering fallback to `_run(["grep", "-m1", "model name", "/proc/cpuinfo"])`. The output string is `model name\t: Intel(R) Core(TM) i7-8750H CPU @ 2.20GHz`. Because this line is not parsed to extract the value after the colon, the literal string `"model name\t: Intel..."` is stored in the database, displayed in the GUI, and printed in generated reports.
- **Remedy:** Split by `:` and take `parts[1].strip()`.

---

### MOD-13: Predictable Temporary Benchmark File in Root Mounts
- **File & Lines:** `diagnostics/storage_diag.py:48, 62-65`
- **Component:** `diagnostics/storage_diag.py` (`_seq_write_speed`)
- **Description:** `_seq_write_speed()` creates a fixed temporary file at `fpath = os.path.join(path, ".jocheck_bench_tmp")`.
  1. If `path` is `/` (root partition) and JoCheck is run as an unprivileged user, `os.access("/", os.W_OK)` is `False`, skipping write benchmarks entirely even though the user has full write access in `/tmp` and home directories.
  2. If run as root or in shared directories, writing to a fixed predictable filename introduces symlink creation race conditions (CWE-59).
- **Remedy:** Use `tempfile.NamedTemporaryFile(dir=path)` and fallback to `~/.jocheck` or `/tmp` for the benchmark write test.

---

## 3. Minor Issues

### MIN-01: Missing Database Indexes on Foreign Key Columns
- **File & Lines:** `database/db.py:31-48`
- **Component:** `database/db.py` (`_init_schema`)
- **Description:** Foreign key columns `sessions.machine_id` and `test_results.session_id` lack indexes. Queries in `get_machine_history()` and `get_session()` perform sequential full-table scans.
- **Remedy:** Add `CREATE INDEX IF NOT EXISTS idx_sessions_mid ON sessions(machine_id);` and `CREATE INDEX IF NOT EXISTS idx_results_sid ON test_results(session_id);`.

---

### MIN-02: SQLite Connection Is Never Closed on Application Exit
- **File & Lines:** `database/db.py:164-165`, `main.py:493-498`
- **Component:** `main.py` (`main`)
- **Description:** `JoCheckDB.close()` is defined but never invoked in `main.py`. When the GUI window is closed, the process terminates without closing the database connection or waiting for pending transactions.
- **Remedy:** Register a window close protocol handler (`self.protocol("WM_DELETE_WINDOW", self._on_close)`) that calls `self.db.close()`.

---

### MIN-03: Potential Inconsistency When Syncing Active SQLite Database via rclone
- **File & Lines:** `sync.py:45-48`
- **Component:** `sync.py` (`sync_to_gdrive`)
- **Description:** `sync_to_gdrive()` runs `rclone sync` on `~/.jocheck`. If JoCheck is actively executing tests or writing results when sync is triggered, copying live SQLite database files (and transient WAL/journal files) can result in a corrupted database copy on Google Drive.
- **Remedy:** Use SQLite's online backup API or execute `VACUUM INTO '<temp_backup_path>'` and sync the clean backup file.

---

### MIN-04: RAM Benchmark Measures Python Loop Overhead Rather Than Memory Bandwidth
- **File & Lines:** `diagnostics/ram_diag.py:46-53`
- **Component:** `diagnostics/ram_diag.py` (`run_ram_diagnostics`)
- **Description:** In the memory speed benchmark:
  ```python
  for i in range(0, size, 4096):
      buf[i] = i & 0xFF
  ```
  The loop touches only 1 byte every 4096 bytes (16 KB total touched out of 64 MB), but divides the entire 64 MB by elapsed time. This calculates a synthetic number dominated by Python interpreter loop dispatch overhead rather than true hardware DRAM throughput.
- **Remedy:** Use `memoryview` block slice assignments (e.g. `buf[:] = b'X' * size`) or standard memory copy benchmarking.

---

### MIN-05: Dead Code and Unused Imports
- **File & Lines:** `diagnostics/ram_diag.py:4`, `reports/generator.py:129`, `main.py:489-490`
- **Component:** Multiple files
- **Description:**
  - `diagnostics/ram_diag.py`: `import multiprocessing` is unused.
  - `reports/generator.py`: `from reportlab.lib.enums import TA_CENTER` is unused.
  - `main.py`: `_load_machines(self): pass` is an empty stub.
- **Remedy:** Clean up unused imports and remove dead stub methods.

---

### MIN-06: `_rename_machine` Modal Dialog Blocks Event Loop Without Current Value
- **File & Lines:** `main.py:481-488`
- **Component:** `main.py` (`_rename_machine`)
- **Description:** `CTkInputDialog` blocks the main loop, and does not display the machine's existing name as an editable default value in the input field.
- **Remedy:** Provide an editable dialog that pre-populates `current_name`.

---

### MIN-07: Non-Descriptive OS Name on Linux Systems
- **File & Lines:** `diagnostics/system_info.py:67`
- **Component:** `diagnostics/system_info.py` (`get_system_info`)
- **Description:** `"os_name": f"{platform.system()} {platform.version().split()[0] if platform.version() else ''}".strip()` produces strings like `"Linux #1"` on Ubuntu rather than friendly distro strings such as `"Ubuntu 24.04 LTS"`.
- **Remedy:** Use `platform.freedesktop_os_release()` (Python 3.10+) or read `/etc/os-release`.

---

## 4. Verification Checklists

### Thread Safety Checklist
| Check | Status | Notes |
|:---|:---:|:---|
| Background threads do not directly call `.configure()` / `.insert()` | ⚠️ Mixed | `self.after(0, ...)` is used, but callbacks reference destroyed widgets if tabs are changed. |
| Background threads do not query `tk.Variable` | ❌ FAIL | Line 281 in `main.py` queries `BooleanVar.get()` from worker thread. |
| Thread-safe SQLite access | ❌ FAIL | Single `sqlite3.Connection` shared across worker threads and UI thread without locking. |
| Daemon threads cleanly terminate | ⚠️ Warning | Multiprocessing pool workers and subprocesses lack explicit cancellation cleanup. |

### Security Checklist
| Check | Status | Notes |
|:---|:---:|:---|
| SQL Parameterization | ✅ PASS | All SQL queries in `database/db.py` use parameterized `?` placeholders. No SQLi. |
| Shell Injection | ✅ PASS | All diagnostics use `subprocess.run(list_args, shell=False)`. |
| Import-time Shell Execution | ❌ FAIL | `main.py:18` uses `os.system("pip install...")`. |
| Symlink / Tempfile Safety | ⚠️ Warning | `storage_diag.py` uses fixed `.jocheck_bench_tmp` in mount root. |
