"""Bộ kiểm soát ứng dụng theo danh sách cho phép/chặn và mã băm SHA-256 (F2, NT4)."""
import datetime as dt
import hashlib
import os
from typing import Callable


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


class AppController:
    def __init__(self):
        self._hash_cache: dict[tuple[str, int, int], str] = {}

    def get_exe_hash(self, exe_path: str) -> str:
        if not exe_path or not os.path.isfile(exe_path):
            return ""
        try:
            st = os.stat(exe_path)
            key = (exe_path, st.st_mtime_ns, st.st_size)
            if key not in self._hash_cache:
                self._hash_cache[key] = file_sha256(exe_path)
            return self._hash_cache[key]
        except OSError:
            return ""

    @staticmethod
    def slot_allowed(policy: dict, now_local: dt.datetime) -> bool:
        matrix = policy.get("schedule_matrix")
        if not matrix or len(matrix) != 7:
            return True
        row = matrix[now_local.weekday()]
        if len(row) != 48:
            return True
        slot = now_local.hour * 2 + (now_local.minute // 30)
        return row[slot] == "1"

    @staticmethod
    def match_app(policy: dict, proc_name: str, exe_hash: str) -> dict | None:
        apps = policy.get("apps", [])
        if exe_hash:
            for a in apps:
                if a.get("sha256") and a["sha256"].lower() == exe_hash.lower():
                    return a
        pname = proc_name.lower()
        for a in apps:
            if a.get("exe", "").lower() == pname:
                return a
        return None

    def check_process(
        self,
        policy: dict,
        proc_name: str,
        exe_path: str = "",
        exe_hash: str = "",
        locked: bool = False,
        used_today_min: int = 0,
        group_used_min: dict[str, int] | None = None,
        now_local: dt.datetime | None = None,
    ) -> tuple[bool, str, dict | None]:
        """Trả về (allowed, reason_code, matched_app)."""
        now_local = now_local or dt.datetime.now()
        h = exe_hash or self.get_exe_hash(exe_path)
        app = self.match_app(policy, proc_name, h)
        if not app:
            return True, "", None
        if locked:
            return False, "locked", app
        if not app.get("enabled", True):
            return False, "disabled", app
        if not self.slot_allowed(policy, now_local):
            return False, "schedule_closed", app
        daily_lim = policy.get("daily_limit_min", 0)
        if daily_lim > 0 and used_today_min >= daily_lim:
            return False, "daily_limit", app
        grp = policy.get("groups", {}).get(app.get("group", ""))
        if grp:
            hm = now_local.strftime("%H:%M")
            if grp["days"][now_local.weekday()] != "1" or not (grp["start"] <= hm < grp["end"]):
                return False, "group_closed", app
            glim = grp.get("limit_min", 0)
            gused = (group_used_min or {}).get(app["group"], 0)
            if glim > 0 and gused >= glim:
                return False, "group_limit", app
        return True, "", app

    def enforce_once(
        self,
        policy: dict,
        locked: bool,
        used_today_min: int,
        group_used_min: dict[str, int] | None = None,
        now_local: dt.datetime | None = None,
        on_block: Callable[[dict, str], None] | None = None,
    ) -> list[tuple[str, str]]:
        """Quét các tiến trình đang chạy bằng psutil, chặn tiến trình vi phạm."""
        import psutil

        blocked = []
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                name = proc.info.get("name") or ""
                exe_path = proc.info.get("exe") or ""
                allowed, reason, app = self.check_process(
                    policy, name, exe_path=exe_path, locked=locked,
                    used_today_min=used_today_min, group_used_min=group_used_min, now_local=now_local,
                )
                if not allowed and app:
                    proc.terminate()
                    blocked.append((app["exe"], reason))
                    if on_block:
                        on_block(app, reason)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        return blocked
