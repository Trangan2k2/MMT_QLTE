"""Kho dữ liệu cục bộ (SQLite) của OGK-Agent: lưu chính sách, hàng đợi sự kiện offline và trạng thái."""
import datetime as dt
import json
import sqlite3
import threading
from pathlib import Path

from .secret_box import SecretBox

SECRET_KEYS = frozenset({"access_token", "refresh_token"})   # mã hóa AES-GCM khi lưu (F5)


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat()


class LocalStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._box = SecretBox(self.db_path.parent / "agent.key")
        self.utc_now = _now_iso   # AgentRunner thay bằng đồng hồ tin cậy: giờ của sự kiện và hạn chính sách ngoại tuyến
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self):
        with self._lock:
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
        if k in SECRET_KEYS and v:
            v = self._box.encrypt(v)
        with self._lock:
            self.conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)", (k, v))
            self.conn.commit()

    def get_kv(self, k: str, default: str = "") -> str:
        with self._lock:
            row = self.conn.execute("SELECT v FROM kv WHERE k = ?", (k,)).fetchone()
        if not row:
            return default
        return self._box.decrypt(row[0]) if k in SECRET_KEYS else row[0]

    def save_policy(self, version: int, body: dict, sig: str):
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO policy_cache(id, version, body, sig, cached_at) VALUES (1, ?, ?, ?, ?)",
                (version, json.dumps(body, ensure_ascii=False), sig, self.utc_now()),
            )
            self.conn.commit()

    def touch_policy(self):
        """Ghi nhận vừa liên lạc được với máy chủ: hạn N ngày ngoại tuyến tính từ lần cuối này."""
        with self._lock:
            self.conn.execute("UPDATE policy_cache SET cached_at = ? WHERE id = 1", (self.utc_now(),))
            self.conn.commit()

    def load_policy(self) -> tuple[dict | None, str | None, str | None]:
        with self._lock:
            row = self.conn.execute("SELECT body, sig, cached_at FROM policy_cache WHERE id = 1").fetchone()
            if not row:
                return None, None, None
            return json.loads(row[0]), row[1], row[2]

    def save_daily_state(
        self,
        day_iso: str,
        used_sec: float,
        extra_min: int = 0,
        locked: bool = False,
        locked_by_quota: bool = False,
        group_sec: dict[str, float] | None = None,
        locked_by_schedule: bool = False,
    ):
        payload = {
            "date": day_iso,
            "used_sec": round(max(0.0, float(used_sec)), 2),
            "extra_min": int(extra_min),
            "locked": bool(locked),
            "locked_by_quota": bool(locked_by_quota),
            "locked_by_schedule": bool(locked_by_schedule),
            "group_sec": {k: round(max(0.0, float(v)), 2) for k, v in (group_sec or {}).items()},
        }
        self.set_kv("daily_state", json.dumps(payload, ensure_ascii=False))

    def load_daily_state(self, day_iso: str) -> dict:
        default = {
            "date": day_iso,
            "used_sec": 0.0,
            "extra_min": 0,
            "locked": False,
            "locked_by_quota": False,
            "locked_by_schedule": False,
            "group_sec": {},
        }
        raw = self.get_kv("daily_state")
        if not raw:
            return default
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return default
        if data.get("date") != day_iso:
            return default
        return {
            "date": day_iso,
            "used_sec": float(data.get("used_sec", 0.0)),
            "extra_min": int(data.get("extra_min", 0)),
            "locked": bool(data.get("locked", False)),
            "locked_by_quota": bool(data.get("locked_by_quota", False)),
            "locked_by_schedule": bool(data.get("locked_by_schedule", False)),
            "group_sec": {str(k): float(v) for k, v in (data.get("group_sec") or {}).items()},
        }

    def enqueue_event(
        self,
        event_id: str,
        ev_type: str,
        subject: str = "",
        duration_sec: int = 0,
        policy_id: int | None = None,
        ts: str | None = None,
    ):
        with self._lock:
            self.conn.execute(
                "INSERT OR IGNORE INTO event_queue(event_id, ts, type, subject, duration_sec, policy_id) VALUES (?, ?, ?, ?, ?, ?)",
                (event_id, ts or (self.utc_now() + "Z"), ev_type, subject[:100], max(0, int(duration_sec)), policy_id),
            )
            self.conn.commit()

    def peek_events(self, limit: int = 200) -> list[dict]:
        with self._lock:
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
        with self._lock:
            self.conn.execute(f"DELETE FROM event_queue WHERE event_id IN ({q})", event_ids)
            self.conn.commit()

    def wipe_local(self):
        with self._lock:
            self.conn.execute("DELETE FROM event_queue")
            self.conn.execute("DELETE FROM kv WHERE k IN ('daily_state', 'prev_daily_state')")
            self.conn.commit()

    def clear_child_data(self):
        """Bỏ sự kiện, chính sách và bộ đếm của hồ sơ cũ để không gửi nhầm sang hồ sơ mới."""
        with self._lock:
            self.conn.execute("DELETE FROM kv WHERE k IN ('daily_state', 'prev_daily_state')")
            self.conn.execute("DELETE FROM policy_cache")
            self.conn.execute("DELETE FROM event_queue")
            self.conn.commit()

    def clear_enrollment(self, keep_server_url: bool = True):
        keys = [
            "device_id",
            "access_token",
            "refresh_token",
            "pubkey",
            "child_name",
            "fingerprint",
            "machine_fp",
            "daily_state",
            "prev_daily_state",
        ]
        if not keep_server_url:
            keys.append("server_url")
        q = ",".join("?" for _ in keys)
        with self._lock:
            self.conn.execute(f"DELETE FROM kv WHERE k IN ({q})", keys)
            self.conn.execute("DELETE FROM policy_cache")
            self.conn.execute("DELETE FROM event_queue")
            self.conn.commit()

    def close(self):
        with self._lock:
            self.conn.close()
