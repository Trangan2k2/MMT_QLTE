"""Kho dữ liệu cục bộ (SQLite) của OGK-Agent: lưu chính sách, hàng đợi sự kiện offline và trạng thái."""
import json
import sqlite3
import datetime as dt
from pathlib import Path


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat()


class LocalStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self):
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS kv (
                k TEXT PRIMARY KEY,
                v TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS policy_cache (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                version INTEGER NOT NULL,
                body TEXT NOT NULL,
                sig TEXT NOT NULL,
                cached_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS event_queue (
                event_id TEXT PRIMARY KEY,
                ts TEXT NOT NULL,
                type TEXT NOT NULL,
                subject TEXT NOT NULL DEFAULT '',
                duration_sec INTEGER NOT NULL DEFAULT 0,
                policy_id INTEGER
            );
            """
        )
        self.conn.commit()

    def set_kv(self, k: str, v: str):
        self.conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)", (k, v))
        self.conn.commit()

    def get_kv(self, k: str, default: str = "") -> str:
        row = self.conn.execute("SELECT v FROM kv WHERE k = ?", (k,)).fetchone()
        return row[0] if row else default

    def save_policy(self, version: int, body: dict, sig: str):
        self.conn.execute(
            "INSERT OR REPLACE INTO policy_cache(id, version, body, sig, cached_at) VALUES (1, ?, ?, ?, ?)",
            (version, json.dumps(body, ensure_ascii=False), sig, _now_iso()),
        )
        self.conn.commit()

    def load_policy(self) -> tuple[dict | None, str | None, str | None]:
        row = self.conn.execute("SELECT body, sig, cached_at FROM policy_cache WHERE id = 1").fetchone()
        if not row:
            return None, None, None
        return json.loads(row[0]), row[1], row[2]

    def enqueue_event(self, event_id: str, ev_type: str, subject: str = "", duration_sec: int = 0,
                      policy_id: int | None = None, ts: str | None = None):
        self.conn.execute(
            "INSERT OR IGNORE INTO event_queue(event_id, ts, type, subject, duration_sec, policy_id) VALUES (?, ?, ?, ?, ?, ?)",
            (event_id, ts or (_now_iso() + "Z"), ev_type, subject[:100], max(0, int(duration_sec)), policy_id),
        )
        self.conn.commit()

    def peek_events(self, limit: int = 200) -> list[dict]:
        rows = self.conn.execute(
            "SELECT event_id, ts, type, subject, duration_sec, policy_id FROM event_queue ORDER BY rowid ASC LIMIT ?",
            (limit,),
        ).fetchall()
        out = []
        for eid, ts, typ, subj, dur, pid in rows:
            item = {"event_id": eid, "ts": ts, "type": typ, "subject": subj, "duration_sec": dur}
            if pid is not None:
                item["policy_id"] = pid
            out.append(item)
        return out

    def ack_events(self, event_ids: list[str]):
        if not event_ids:
            return
        q = ",".join("?" for _ in event_ids)
        self.conn.execute(f"DELETE FROM event_queue WHERE event_id IN ({q})", event_ids)
        self.conn.commit()

    def wipe_local(self):
        self.conn.execute("DELETE FROM event_queue")
        self.conn.commit()

    def close(self):
        self.conn.close()
