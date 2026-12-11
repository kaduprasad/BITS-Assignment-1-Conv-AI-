"""SQLite persistence for sightings, dialogue sessions and the action audit log."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

ACTION_STATUSES = ("SUCCESS", "SIMULATED", "FAILED", "PENDING_APPROVAL")

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS sightings (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT UNIQUE,
    species_id TEXT NOT NULL,
    site_id TEXT NOT NULL,
    lat REAL NOT NULL,
    lon REAL NOT NULL,
    observed_on TEXT NOT NULL,
    observed_time TEXT,
    count INTEGER NOT NULL CHECK (count > 0),
    observer_id TEXT NOT NULL,
    evidence TEXT,
    status TEXT NOT NULL DEFAULT 'submitted'
        CHECK (status IN ('submitted', 'accepted', 'pending_review', 'rejected')),
    verdict TEXT,
    score REAL,
    findings TEXT,
    decided_by TEXT CHECK (decided_by IN ('auto', 'coordinator')),
    session_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sightings_species_date ON sightings (species_id, observed_on);
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS action_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT,
    action TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN {ACTION_STATUSES}),
    detail TEXT,
    created_at TEXT NOT NULL
);
"""

SIGHTING_FIELDS = ("species_id", "site_id", "lat", "lon", "observed_on", "observed_time", "count",
                   "observer_id", "evidence")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Storage:
    def __init__(self, db_path: Path | str):
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        with self._lock:
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        rec = dict(row)
        rec["findings"] = json.loads(rec["findings"]) if rec.get("findings") else []
        rec.pop("seq", None)
        return rec

    # sightings
    def insert_sighting(self, rec: dict, session_id: str | None = None) -> str:
        values = [rec.get(f) for f in SIGHTING_FIELDS]
        now = _now()
        with self._conn() as conn:
            cur = conn.execute(
                f"INSERT INTO sightings ({', '.join(SIGHTING_FIELDS)}, session_id, created_at, updated_at) "
                f"VALUES ({', '.join('?' * len(SIGHTING_FIELDS))}, ?, ?, ?)", (*values, session_id, now, now))
            sid = f"S-{cur.lastrowid:04d}"
            conn.execute("UPDATE sightings SET id = ? WHERE seq = ?", (sid, cur.lastrowid))
        return sid

    def update_verification(self, sighting_id: str, verdict: str, score: float, findings: list[dict],
                            status: str | None = None) -> None:
        with self._conn() as conn:
            if status:
                conn.execute("UPDATE sightings SET verdict=?, score=?, findings=?, status=?, decided_by='auto', "
                             "updated_at=? WHERE id=?",
                             (verdict, score, json.dumps(findings), status, _now(), sighting_id))
            else:
                conn.execute("UPDATE sightings SET verdict=?, score=?, findings=?, updated_at=? WHERE id=?",
                             (verdict, score, json.dumps(findings), _now(), sighting_id))

    def set_status(self, sighting_id: str, status: str) -> bool:
        """Coordinator decision on a record."""
        with self._conn() as conn:
            cur = conn.execute("UPDATE sightings SET status=?, decided_by='coordinator', updated_at=? WHERE id=?",
                               (status, _now(), sighting_id))
            return cur.rowcount == 1

    def get_sighting(self, sighting_id: str) -> dict | None:
        with self._conn() as conn:
            return self._row(conn.execute("SELECT * FROM sightings WHERE id=?", (sighting_id,)).fetchone())

    def list_sightings(self, status: str | None = None, species_id: str | None = None,
                       site_id: str | None = None, observed_on: str | None = None, limit: int = 100) -> list[dict]:
        clauses, params = [], []
        for col, val in (("status", status), ("species_id", species_id), ("site_id", site_id),
                         ("observed_on", observed_on)):
            if val:
                clauses.append(f"{col} = ?")
                params.append(val)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._conn() as conn:
            rows = conn.execute(f"SELECT * FROM sightings {where} ORDER BY seq LIMIT ?", (*params, limit)).fetchall()
        return [self._row(r) for r in rows]

    def verification_history(self, species_id: str, observer_id: str) -> list[dict]:
        """Records the verifier compares against: same species (duplicates) or same observer (travel conflicts)."""
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM sightings WHERE species_id = ? OR observer_id = ? ORDER BY seq",
                                (species_id, observer_id)).fetchall()
        return [self._row(r) for r in rows]

    def count_sightings(self) -> int:
        with self._conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM sightings").fetchone()[0]

    # sessions
    def load_session(self, session_id: str) -> dict | None:
        with self._conn() as conn:
            row = conn.execute("SELECT state FROM sessions WHERE session_id=?", (session_id,)).fetchone()
        return json.loads(row["state"]) if row else None

    def save_session(self, session_id: str, state: dict) -> None:
        with self._conn() as conn:
            conn.execute("INSERT INTO sessions (session_id, state, updated_at) VALUES (?, ?, ?) "
                         "ON CONFLICT(session_id) DO UPDATE SET state=excluded.state, updated_at=excluded.updated_at",
                         (session_id, json.dumps(state), _now()))

    # action log
    def log_action(self, session_id: str | None, action: str, status: str, detail: str) -> None:
        if status not in ACTION_STATUSES:
            raise ValueError(f"Invalid action status {status!r}")
        with self._conn() as conn:
            conn.execute("INSERT INTO action_log (session_id, action, status, detail, created_at) VALUES (?, ?, ?, ?, ?)",
                         (session_id, action, status, detail, _now()))

    def list_actions(self, session_id: str | None = None, limit: int = 200) -> list[dict]:
        with self._conn() as conn:
            if session_id:
                rows = conn.execute("SELECT * FROM action_log WHERE session_id=? ORDER BY id LIMIT ?",
                                    (session_id, limit)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM action_log ORDER BY id LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
