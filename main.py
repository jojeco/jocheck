#!/usr/bin/env python3
"""JoCheck — PC Diagnostic & History Platform"""

import sys
import os
import threading
import json
import datetime
from pathlib import Path

# Ensure local package imports work regardless of cwd
sys.path.insert(0, str(Path(__file__).parent))

try:
    import customtkinter as ctk
except ImportError:
    print("customtkinter is not installed. Run ./install.sh first, or:")
    print("  python3 -m pip install --break-system-packages customtkinter")
    sys.exit(1)

import tkinter as tk
from tkinter import messagebox, filedialog

from database.db import JoCheckDB
from diagnostics.system_info import get_system_info
from diagnostics.cpu_diag import run_cpu_diagnostics
from diagnostics.ram_diag import run_ram_diagnostics
from diagnostics.gpu_diag import run_gpu_diagnostics
from diagnostics.storage_diag import run_storage_diagnostics
from diagnostics.fans_diag import run_fans_diagnostics
from diagnostics.io_diag import run_io_diagnostics
from diagnostics.network_diag import run_network_diagnostics
from reports.generator import save_reports
from sync import sync_to_gdrive, rclone_available, gdrive_configured

# ── Config ──────────────────────────────────────────────────────────────────
DATA_DIR = Path.home() / ".jocheck"
DB_PATH = str(DATA_DIR / "jocheck.db")
REPORTS_DIR = str(DATA_DIR / "reports")

STATUS_COLOR = {
    "PASS": "#22c55e",   # green
    "WARN": "#f59e0b",   # amber
    "FAIL": "#ef4444",   # red
    "RUNNING": "#60a5fa", # blue
    "PENDING": "#6b7280", # grey
}

TESTS = {
    "System Info": None,  # special — always runs first
    "CPU":         run_cpu_diagnostics,
    "RAM":         run_ram_diagnostics,
    "GPU":         run_gpu_diagnostics,
    "Storage":     run_storage_diagnostics,
    "Fans/Temps":  run_fans_diagnostics,
    "I/O & Ports": run_io_diagnostics,
    "Network":     run_network_diagnostics,
}

# ── App ───────────────────────────────────────────────────────────────────────

class JoCheckApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("JoCheck")
        self.geometry("1100x720")
        self.minsize(900, 600)

        self.db = JoCheckDB(DB_PATH)
        self._sys_info = None
        self._session_id = None
        self._test_results = {}
        self._running = False

        self._build_layout()
        self._load_machines()

    # ── Layout ────────────────────────────────────────────────────────────────

    def _build_layout(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Sidebar
        self._sidebar = ctk.CTkFrame(self, width=220, corner_radius=0,
                                     fg_color=("#1a1a2e", "#0d0d1a"))
        self._sidebar.grid(row=0, column=0, sticky="nsew")
        self._sidebar.grid_rowconfigure(6, weight=1)

        ctk.CTkLabel(self._sidebar, text="JoCheck", font=ctk.CTkFont(size=20, weight="bold"),
                     text_color="#60a5fa").grid(row=0, column=0, padx=20, pady=(20, 5))
        ctk.CTkLabel(self._sidebar, text="Diagnostic Platform",
                     font=ctk.CTkFont(size=11), text_color="#6b7280").grid(row=1, column=0, padx=20)

        self._nav_run_btn = ctk.CTkButton(self._sidebar, text="Run Diagnostics", command=self._show_run,
                      fg_color="#2563eb", hover_color="#1d4ed8")
        self._nav_run_btn.grid(row=2, column=0, padx=15, pady=(20,5), sticky="ew")
        self._nav_history_btn = ctk.CTkButton(self._sidebar, text="Machine History", command=self._show_history,
                      fg_color="#374151", hover_color="#4b5563")
        self._nav_history_btn.grid(row=3, column=0, padx=15, pady=5, sticky="ew")

        self._machine_label = ctk.CTkLabel(self._sidebar, text="Detecting machine...",
                                           font=ctk.CTkFont(size=10), text_color="#9ca3af",
                                           wraplength=190, justify="left")
        self._machine_label.grid(row=7, column=0, padx=15, pady=10, sticky="sw")

        # Main content area
        self._content = ctk.CTkFrame(self, fg_color=("gray90", "#111827"))
        self._content.grid(row=0, column=1, sticky="nsew", padx=0, pady=0)
        self._content.grid_columnconfigure(0, weight=1)
        self._content.grid_rowconfigure(0, weight=1)

        self._show_run()
        threading.Thread(target=self._detect_machine, daemon=True).start()

    def _clear_content(self):
        for w in self._content.winfo_children():
            w.destroy()

    # ── Machine detection ─────────────────────────────────────────────────────

    def _detect_machine(self):
        info = get_system_info()
        self._sys_info = info
        self.db.upsert_machine(info)
        label = f"{info['hostname']}\n{info['cpu_model'][:30]}\n{info['ram_gb']}GB RAM · {info['gpu_name'][:20]}"
        self.after(0, lambda: self._machine_label.configure(text=label))

    # ── Run view ──────────────────────────────────────────────────────────────

    def _show_run(self):
        self._clear_content()
        frame = ctk.CTkFrame(self._content, fg_color="transparent")
        frame.grid(sticky="nsew", padx=30, pady=25)
        frame.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(frame, text="Run Diagnostics",
                     font=ctk.CTkFont(size=22, weight="bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(frame, text="Select tests to run, or run all at once.",
                     font=ctk.CTkFont(size=12), text_color="#9ca3af").grid(row=1, column=0, sticky="w", pady=(0,15))

        # Test cards
        self._test_vars = {}
        self._test_cards = {}
        self._test_status_labels = {}

        tests_frame = ctk.CTkScrollableFrame(frame, fg_color="transparent")
        tests_frame.grid(row=2, column=0, sticky="ew")
        tests_frame.grid_columnconfigure(0, weight=1)

        test_names = [t for t in TESTS if t != "System Info"]
        for i, name in enumerate(test_names):
            card = ctk.CTkFrame(tests_frame, corner_radius=10, fg_color=("#fff", "#1f2937"),
                                border_width=1, border_color="#374151")
            card.grid(row=i, column=0, sticky="ew", pady=5)
            card.grid_columnconfigure(1, weight=1)

            var = tk.BooleanVar(value=True)
            self._test_vars[name] = var
            cb = ctk.CTkCheckBox(card, text="", variable=var, width=30)
            cb.grid(row=0, column=0, padx=(12,0), pady=12)

            ctk.CTkLabel(card, text=name, font=ctk.CTkFont(size=14, weight="bold")).grid(
                row=0, column=1, sticky="w", padx=10)

            status_lbl = ctk.CTkLabel(card, text="PENDING", font=ctk.CTkFont(size=12),
                                       text_color=STATUS_COLOR["PENDING"])
            status_lbl.grid(row=0, column=2, padx=15)
            self._test_status_labels[name] = status_lbl

            btn = ctk.CTkButton(card, text="Run", width=60,
                                command=lambda n=name: self._run_single(n),
                                fg_color="#374151", hover_color="#4b5563", height=30)
            btn.grid(row=0, column=3, padx=12, pady=8)
            self._test_cards[name] = card

        # Results detail area
        self._results_text = ctk.CTkTextbox(frame, height=200, font=ctk.CTkFont(family="monospace", size=12),
                                             fg_color="#0d0d1a", text_color="#d1fae5")
        self._results_text.grid(row=3, column=0, sticky="ew", pady=(15,0))
        self._results_text.insert("end", "Results will appear here...\n")
        self._results_text.configure(state="disabled")

        # Bottom buttons
        btn_frame = ctk.CTkFrame(frame, fg_color="transparent")
        btn_frame.grid(row=4, column=0, sticky="ew", pady=(15,0))

        ctk.CTkButton(btn_frame, text="Run All Tests", command=self._run_all,
                      fg_color="#2563eb", hover_color="#1d4ed8", height=40,
                      font=ctk.CTkFont(size=14, weight="bold")).pack(side="left")

        ctk.CTkButton(btn_frame, text="Save Report", command=self._save_report,
                      fg_color="#374151", hover_color="#4b5563", height=40).pack(side="left", padx=(10,0))

        ctk.CTkButton(btn_frame, text="Reset", command=self._reset_run,
                      fg_color="#374151", hover_color="#4b5563", height=40).pack(side="left", padx=(10,0))

        ctk.CTkButton(btn_frame, text="Sync to Drive", command=self._gdrive_sync,
                      fg_color="#065f46", hover_color="#047857", height=40).pack(side="right")

    def _set_test_status(self, name: str, status: str):
        lbl = self._test_status_labels.get(name)
        if lbl:
            color = STATUS_COLOR.get(status, "#9ca3af")
            def _do():
                if lbl.winfo_exists():
                    lbl.configure(text=status, text_color=color)
            self.after(0, _do)

    def _append_result(self, text: str):
        def _do():
            if not self._results_text.winfo_exists():
                return
            self._results_text.configure(state="normal")
            self._results_text.insert("end", text + "\n")
            self._results_text.see("end")
            self._results_text.configure(state="disabled")
        self.after(0, _do)

    def _set_nav_enabled(self, enabled: bool):
        def _do():
            state = "normal" if enabled else "disabled"
            if self._nav_run_btn.winfo_exists():
                self._nav_run_btn.configure(state=state)
            if self._nav_history_btn.winfo_exists():
                self._nav_history_btn.configure(state=state)
        self.after(0, _do)

    def _run_single(self, name: str):
        if self._running:
            return
        self._running = True
        self._set_nav_enabled(False)
        threading.Thread(target=self._exec_test, args=(name,), daemon=True).start()

    def _run_all(self):
        if self._running:
            return
        self._running = True
        self._set_nav_enabled(False)
        # Read checkbox state on the main/GUI thread — tkinter Variables
        # are not thread-safe to read from a background worker thread.
        selected = {name: var.get() for name, var in self._test_vars.items()}
        threading.Thread(target=self._exec_all, args=(selected,), daemon=True).start()

    def _exec_test(self, name: str):
        try:
            if not self._sys_info:
                self._append_result("Waiting for machine detection...")
                import time; time.sleep(1)
                if not self._sys_info:
                    self._sys_info = get_system_info()
                    self.db.upsert_machine(self._sys_info)

            if self._session_id is None:
                self._session_id = self.db.start_session(
                    self._sys_info["machine_id"], notes="Manual run"
                )

            self._set_test_status(name, "RUNNING")
            self._append_result(f"\n[{name}] Running...")

            fn = TESTS.get(name)
            if fn is None:
                return

            result = fn()
            status = result.get("status", "PASS")
            score = result.get("score")
            notes = result.get("notes", [])

            self._test_results[name] = result
            self.db.save_result(self._session_id, name, status, score, result)
            self._set_test_status(name, status)

            self._append_result(f"[{name}] {status} | Score: {score}")
            for note in notes:
                self._append_result(f"  → {note}")
        except Exception as e:
            self._set_test_status(name, "FAIL")
            self._append_result(f"[{name}] ERROR: {e}")
        finally:
            self._running = False
            self._set_nav_enabled(True)

    def _exec_all(self, selected: dict = None):
        selected = selected or {}
        try:
            if not self._sys_info:
                self._sys_info = get_system_info()
                self.db.upsert_machine(self._sys_info)

            self._session_id = self.db.start_session(
                self._sys_info["machine_id"], notes="Full run"
            )
            self._append_result(f"\n=== Full Diagnostic — {datetime.datetime.now().strftime('%H:%M:%S')} ===")

            for name, fn in TESTS.items():
                if name == "System Info":
                    continue
                if not selected.get(name, True):
                    self._append_result(f"[{name}] SKIPPED")
                    continue

                self._set_test_status(name, "RUNNING")
                self._append_result(f"\n[{name}] Running...")
                try:
                    result = fn()
                    status = result.get("status", "PASS")
                    score = result.get("score")
                    notes = result.get("notes", [])
                    self._test_results[name] = result
                    self.db.save_result(self._session_id, name, status, score, result)
                    self._set_test_status(name, status)
                    self._append_result(f"[{name}] {status} | Score: {score}")
                    for note in notes:
                        self._append_result(f"  → {note}")
                except Exception as e:
                    self._set_test_status(name, "FAIL")
                    self._append_result(f"[{name}] ERROR: {e}")

            self.db.end_session(self._session_id)
            self._append_result("\n=== Diagnostic complete ===")
        except Exception as e:
            self._append_result(f"ERROR: {e}")
        finally:
            self._running = False
            self._set_nav_enabled(True)

    def _reset_run(self):
        self._session_id = None
        self._test_results = {}
        for name, lbl in self._test_status_labels.items():
            lbl.configure(text="PENDING", text_color=STATUS_COLOR["PENDING"])
        self._results_text.configure(state="normal")
        self._results_text.delete("1.0", "end")
        self._results_text.insert("end", "Results will appear here...\n")
        self._results_text.configure(state="disabled")

    def _save_report(self):
        if not self._sys_info or not self._session_id:
            messagebox.showwarning("No Results", "Run diagnostics first.")
            return
        session = self.db.get_session(self._session_id)
        if not session or not session.get("tests"):
            messagebox.showwarning("No Results", "No test results to save yet.")
            return

        out_dir = filedialog.askdirectory(title="Choose output folder", initialdir=REPORTS_DIR)
        if not out_dir:
            return

        machine = self.db.get_machine(self._sys_info["machine_id"])
        saved = save_reports(machine, session, out_dir, formats=["md", "txt", "pdf"])
        msg = "Reports saved:\n" + "\n".join(f"• {k.upper()}: {v}" for k, v in saved.items())
        messagebox.showinfo("Saved", msg)

    # ── History view ──────────────────────────────────────────────────────────

    def _show_history(self):
        self._clear_content()
        frame = ctk.CTkFrame(self._content, fg_color="transparent")
        frame.grid(sticky="nsew", padx=30, pady=25)
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(frame, text="Machine History",
                     font=ctk.CTkFont(size=22, weight="bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(frame, text="All computers diagnosed — click a machine to see its sessions.",
                     font=ctk.CTkFont(size=12), text_color="#9ca3af").grid(row=1, column=0, sticky="w", pady=(0,15))

        machines = self.db.get_all_machines()

        if not machines:
            ctk.CTkLabel(frame, text="No diagnostic history yet.\nRun diagnostics to see results here.",
                         font=ctk.CTkFont(size=14), text_color="#6b7280").grid(row=2, column=0, pady=40)
            return

        pane = ctk.CTkScrollableFrame(frame, fg_color="transparent")
        pane.grid(row=2, column=0, sticky="nsew")
        pane.grid_columnconfigure(0, weight=1)

        for i, m in enumerate(machines):
            card = ctk.CTkFrame(pane, corner_radius=10, fg_color=("#fff", "#1f2937"),
                                border_width=1, border_color="#374151", cursor="hand2")
            card.grid(row=i, column=0, sticky="ew", pady=5)
            card.grid_columnconfigure(1, weight=1)
            card.bind("<Button-1>", lambda e, mid=m["machine_id"]: self._show_machine_sessions(mid))

            display = m.get("display_name") or m.get("hostname", "?")
            ctk.CTkLabel(card, text=display,
                         font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=0, padx=15, pady=(10,2), sticky="w")
            ctk.CTkLabel(card, text=m.get("cpu_model", "?"),
                         font=ctk.CTkFont(size=11), text_color="#9ca3af").grid(row=1, column=0, padx=15, pady=(0,10), sticky="w")

            info_text = f"{m.get('ram_gb', '?')}GB RAM  ·  {m.get('gpu_name', '?')}  ·  {m.get('session_count', 0)} sessions"
            ctk.CTkLabel(card, text=info_text,
                         font=ctk.CTkFont(size=11), text_color="#6b7280").grid(row=0, column=1, padx=10, pady=10, sticky="e")

            last = m.get("last_seen", "")[:10]
            ctk.CTkLabel(card, text=f"Last: {last}",
                         font=ctk.CTkFont(size=11), text_color="#6b7280").grid(row=1, column=1, padx=10, pady=(0,10), sticky="e")

            mid = m["machine_id"]
            cname = m.get("display_name") or m.get("hostname", "?")
            ctk.CTkButton(card, text="Rename", width=70, height=26,
                          fg_color="#374151", hover_color="#4b5563",
                          command=lambda i=mid, n=cname: self._rename_machine(i, n)
                          ).grid(row=2, column=0, columnspan=2, sticky="e", padx=15, pady=(0,8))

    def _show_machine_sessions(self, machine_id: str):
        self._clear_content()
        frame = ctk.CTkFrame(self._content, fg_color="transparent")
        frame.grid(sticky="nsew", padx=30, pady=25)
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=1)

        machine = self.db.get_machine(machine_id)
        history = self.db.get_machine_history(machine_id)

        ctk.CTkButton(frame, text="← Back", command=self._show_history,
                      fg_color="transparent", hover_color="#374151", width=80).grid(row=0, column=0, sticky="w")

        ctk.CTkLabel(frame, text=machine.get("hostname", "?"),
                     font=ctk.CTkFont(size=20, weight="bold")).grid(row=1, column=0, sticky="w", pady=(5,0))
        ctk.CTkLabel(frame, text=f"{machine.get('cpu_model', '?')} · {machine.get('ram_gb', '?')}GB RAM · {machine.get('gpu_name', '?')}",
                     font=ctk.CTkFont(size=12), text_color="#9ca3af").grid(row=2, column=0, sticky="w")

        pane = ctk.CTkScrollableFrame(frame, fg_color="transparent")
        pane.grid(row=3, column=0, sticky="nsew", pady=(15,0))
        pane.grid_columnconfigure(0, weight=1)

        for i, session in enumerate(history):
            s_frame = ctk.CTkFrame(pane, corner_radius=10, fg_color=("#fff", "#1f2937"),
                                   border_width=1, border_color="#374151")
            s_frame.grid(row=i, column=0, sticky="ew", pady=5)
            s_frame.grid_columnconfigure(0, weight=1)

            date = session.get("started_at", "")[:16].replace("T", " ")
            tests = session.get("tests", [])
            statuses = [t.get("status", "?") for t in tests]
            overall = "FAIL" if "FAIL" in statuses else ("WARN" if "WARN" in statuses else "PASS")
            color = STATUS_COLOR.get(overall, "#9ca3af")

            hdr = ctk.CTkFrame(s_frame, fg_color="transparent")
            hdr.grid(row=0, column=0, sticky="ew", padx=15, pady=8)
            hdr.grid_columnconfigure(0, weight=1)

            ctk.CTkLabel(hdr, text=date, font=ctk.CTkFont(size=13, weight="bold")).grid(row=0, column=0, sticky="w")
            ctk.CTkLabel(hdr, text=overall, font=ctk.CTkFont(size=12, weight="bold"),
                         text_color=color).grid(row=0, column=1, sticky="e")

            # Test summary row
            test_row = ctk.CTkFrame(s_frame, fg_color="transparent")
            test_row.grid(row=1, column=0, sticky="ew", padx=15, pady=(0,10))
            for j, t in enumerate(tests):
                name = t.get("test_name", "?")
                st = t.get("status", "?")
                score = t.get("score")
                c = STATUS_COLOR.get(st, "#9ca3af")
                score_str = f" ({int(score)})" if score is not None else ""
                ctk.CTkLabel(test_row, text=f"{name}{score_str}",
                             font=ctk.CTkFont(size=11), text_color=c).grid(row=0, column=j, padx=(0,15))

            # Export button
            ctk.CTkButton(s_frame, text="Export", width=70, height=26,
                          fg_color="#374151", hover_color="#4b5563",
                          command=lambda s=session: self._export_session(machine, s)
                          ).grid(row=2, column=0, sticky="e", padx=15, pady=(0,8))

    def _export_session(self, machine: Dict, session: Dict):
        out_dir = filedialog.askdirectory(title="Choose output folder", initialdir=REPORTS_DIR)
        if not out_dir:
            return
        saved = save_reports(machine, session, out_dir, formats=["md", "txt", "pdf"])
        msg = "Reports saved:\n" + "\n".join(f"• {k.upper()}: {v}" for k, v in saved.items())
        messagebox.showinfo("Saved", msg)

    def _gdrive_sync(self):
        if not rclone_available():
            messagebox.showinfo("rclone Not Found",
                "rclone is not installed.\n\n"
                "Install it with:\n  curl https://rclone.org/install.sh | sudo bash\n\n"
                "Then run: rclone config\n"
                "Create a remote named 'gdrive' of type 'drive'.")
            return
        if not gdrive_configured():
            messagebox.showinfo("Drive Not Configured",
                "No 'gdrive' rclone remote found.\n\n"
                "Run in terminal:\n  rclone config\n"
                "Create a new remote → name it 'gdrive' → type: drive.")
            return

        def _do_sync():
            ok, msg = sync_to_gdrive(str(DATA_DIR))
            self.after(0, lambda: messagebox.showinfo(
                "Sync Complete" if ok else "Sync Failed", msg))

        threading.Thread(target=_do_sync, daemon=True).start()
        messagebox.showinfo("Syncing", "Syncing to Google Drive in background...")

    def _rename_machine(self, machine_id: str, current_name: str):
        dialog = ctk.CTkInputDialog(text=f"Enter new name for this machine:",
                                    title="Rename Machine")
        new_name = dialog.get_input()
        if new_name and new_name.strip():
            self.db.rename_machine(machine_id, new_name.strip())
            self._show_history()  # refresh

    def _load_machines(self):
        pass  # loaded on demand


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    Path(REPORTS_DIR).mkdir(parents=True, exist_ok=True)
    app = JoCheckApp()
    app.mainloop()


if __name__ == "__main__":
    main()
