import sqlite3
import json
import datetime
import threading
from typing import Dict, Any, List, Optional
from pathlib import Path


class JoCheckDB:
    def __init__(self, db_path: str):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._init_schema()

    def _init_schema(self):
        with self._lock:
            self._conn.executescript("""
                CREATE TABLE IF NOT EXISTS machines (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    machine_id  TEXT UNIQUE NOT NULL,
                    hostname    TEXT,
                    display_name TEXT,
                    cpu_model   TEXT,
                    cpu_cores   INTEGER,
                    ram_gb      REAL,
                    gpu_name    TEXT,
                    os_name     TEXT,
                    first_seen  TEXT,
                    last_seen   TEXT
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    machine_id  TEXT NOT NULL,
                    started_at  TEXT NOT NULL,
                    finished_at TEXT,
                    notes       TEXT,
                    FOREIGN KEY (machine_id) REFERENCES machines(machine_id)
                );
                CREATE TABLE IF NOT EXISTS test_results (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id  INTEGER NOT NULL,
                    test_name   TEXT NOT NULL,
                    status      TEXT,
                    score       REAL,
                    result_json TEXT,
                    ran_at      TEXT NOT NULL,
                    FOREIGN KEY (session_id) REFERENCES sessions(id)
                );
            """)
            self._conn.commit()

    def upsert_machine(self, info: Dict[str, Any]) -> str:
        mid = info["machine_id"]
        now = datetime.datetime.now().isoformat()
        with self._lock:
            existing = self._conn.execute(
                "SELECT id FROM machines WHERE machine_id = ?", (mid,)
            ).fetchone()
            if existing:
                self._conn.execute("""
                    UPDATE machines SET hostname=?, cpu_model=?, cpu_cores=?, ram_gb=?,
                    gpu_name=?, os_name=?, last_seen=? WHERE machine_id=?
                """, (info.get("hostname"), info.get("cpu_model"), info.get("cpu_cores"),
                      info.get("ram_gb"), info.get("gpu_name"), info.get("os_name"), now, mid))
            else:
                # Auto-generate display name from hardware
                auto_name = f"{info.get('hostname', 'Machine')} ({info.get('cpu_model', '?')[:20]})"
                self._conn.execute("""
                    INSERT INTO machines (machine_id, hostname, display_name, cpu_model, cpu_cores, ram_gb,
                    gpu_name, os_name, first_seen, last_seen)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                """, (mid, info.get("hostname"), auto_name, info.get("cpu_model"), info.get("cpu_cores"),
                      info.get("ram_gb"), info.get("gpu_name"), info.get("os_name"), now, now))
            self._conn.commit()
        return mid

    def rename_machine(self, machine_id: str, display_name: str):
        with self._lock:
            self._conn.execute(
                "UPDATE machines SET display_name=? WHERE machine_id=?", (display_name, machine_id)
            )
            self._conn.commit()

    def start_session(self, machine_id: str, notes: str = "") -> int:
        now = datetime.datetime.now().isoformat()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO sessions (machine_id, started_at, notes) VALUES (?,?,?)",
                (machine_id, now, notes)
            )
            self._conn.commit()
            return cur.lastrowid

    def end_session(self, session_id: int):
        now = datetime.datetime.now().isoformat()
        with self._lock:
            self._conn.execute(
                "UPDATE sessions SET finished_at=? WHERE id=?", (now, session_id)
            )
            self._conn.commit()

    def save_result(self, session_id: int, test_name: str, status: str,
                    score: Optional[float], result: Dict[str, Any]):
        now = datetime.datetime.now().isoformat()
        with self._lock:
            self._conn.execute("""
                INSERT INTO test_results (session_id, test_name, status, score, result_json, ran_at)
                VALUES (?,?,?,?,?,?)
            """, (session_id, test_name, status, score, json.dumps(result), now))
            self._conn.commit()

    def get_all_machines(self) -> List[Dict]:
        with self._lock:
            rows = self._conn.execute("""
                SELECT m.*, COUNT(s.id) as session_count
                FROM machines m
                LEFT JOIN sessions s ON s.machine_id = m.machine_id
                GROUP BY m.machine_id
                ORDER BY m.last_seen DESC
            """).fetchall()
            return [dict(r) for r in rows]

    def get_machine_history(self, machine_id: str) -> List[Dict]:
        with self._lock:
            sessions = self._conn.execute("""
                SELECT * FROM sessions WHERE machine_id=? ORDER BY started_at DESC
            """, (machine_id,)).fetchall()
            result = []
            for s in sessions:
                sd = dict(s)
                tests = self._conn.execute("""
                    SELECT * FROM test_results WHERE session_id=? ORDER BY ran_at
                """, (s["id"],)).fetchall()
                sd["tests"] = []
                for t in tests:
                    td = dict(t)
                    try:
                        td["result"] = json.loads(td["result_json"] or "{}")
                    except Exception:
                        td["result"] = {}
                    sd["tests"].append(td)
                result.append(sd)
            return result

    def get_session(self, session_id: int) -> Optional[Dict]:
        with self._lock:
            s = self._conn.execute(
                "SELECT * FROM sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not s:
                return None
            sd = dict(s)
            tests = self._conn.execute(
                "SELECT * FROM test_results WHERE session_id=? ORDER BY ran_at", (session_id,)
            ).fetchall()
            sd["tests"] = []
            for t in tests:
                td = dict(t)
                try:
                    td["result"] = json.loads(td["result_json"] or "{}")
                except Exception:
                    td["result"] = {}
                sd["tests"].append(td)
            return sd

    def get_machine(self, machine_id: str) -> Optional[Dict]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM machines WHERE machine_id=?", (machine_id,)
            ).fetchone()
            return dict(row) if row else None

    def close(self):
        with self._lock:
            self._conn.close()


if __name__ == "__main__":
    import tempfile, os
    tmp = tempfile.mktemp(suffix=".db")
    db = JoCheckDB(tmp)
    mid = db.upsert_machine({
        "machine_id": "test-abc123",
        "hostname": "testbox",
        "cpu_model": "Intel i7-8750H",
        "cpu_cores": 6,
        "ram_gb": 16.0,
        "gpu_name": "GTX 1060",
        "os_name": "Ubuntu 24.04",
    })
    sid = db.start_session(mid, notes="test run")
    db.save_result(sid, "CPU", "PASS", 850.0, {"score": 850, "temp_c": 72})
    db.save_result(sid, "RAM", "WARN", 420.0, {"score": 420, "notes": ["high usage"]})
    db.end_session(sid)
    machines = db.get_all_machines()
    print(f"Machines: {len(machines)}")
    history = db.get_machine_history(mid)
    print(f"Sessions: {len(history)}, Tests: {len(history[0]['tests'])}")
    db.close()
    os.remove(tmp)
    print("DB test PASSED")
