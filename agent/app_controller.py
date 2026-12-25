"""Bộ kiểm soát ứng dụng theo danh sách cho phép/chặn, mã băm SHA-256 và đếm thời lượng (F2, NT4)."""
import datetime as dt
import hashlib
import os
import time
from typing import Callable


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


class AppController:
    def __init__(
        self,
        monotonic_fn: Callable[[], float] = time.monotonic,
        initial_group_sec: dict[str, float] | None = None,
    ):
        self._hash_cache: dict[tuple[str, int, int], str] = {}
        self._mono = monotonic_fn
        self._active_apps: dict[str, dict] = {}
        self.group_used_sec: dict[str, float] = {
            str(k): max(0.0, float(v)) for k, v in (initial_group_sec or {}).items()
        }

    def group_used_min(self) -> dict[str, int]:
        return {g: int(sec // 60) for g, sec in self.group_used_sec.items()}

    def reset_daily(self):
        self.group_used_sec.clear()
        now_m = self._mono()
        for sess in self._active_apps.values():
            sess["last_mono"] = now_m
            sess["accum_sec"] = 0.0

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
        daily_exhausted: bool = False,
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
        if daily_exhausted or (daily_lim > 0 and used_today_min >= daily_lim):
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

    def _update_active_apps(
        self,
        active_now: dict[str, dict],
        now_m: float,
        on_stop: Callable[[str, int], None] | None,
        on_start: Callable[[str], None] | None = None,
    ):
        for ekey, app in active_now.items():
            if ekey not in self._active_apps:
                self._active_apps[ekey] = {
                    "exe": app["exe"],
                    "group": app.get("group", "other"),
                    "last_mono": now_m,
                    "accum_sec": 0.0,
                }
                if on_start:
                    on_start(app["exe"])
            else:
                sess = self._active_apps[ekey]
                delta = max(0.0, now_m - sess["last_mono"])
                sess["last_mono"] = now_m
                sess["accum_sec"] += delta
                grp = sess["group"]
                self.group_used_sec[grp] = self.group_used_sec.get(grp, 0.0) + delta

        for ekey in list(self._active_apps.keys()):
            if ekey not in active_now:
                sess = self._active_apps.pop(ekey)
                delta = max(0.0, now_m - sess["last_mono"])
                sess["accum_sec"] += delta
                grp = sess["group"]
                self.group_used_sec[grp] = self.group_used_sec.get(grp, 0.0) + delta
                dur = int(round(sess["accum_sec"]))
                if dur >= 1 and on_stop:
                    on_stop(sess["exe"], dur)

    def flush_running_apps(
        self,
        on_stop: Callable[[str, int], None] | None,
        min_chunk_sec: int = 60,
        force: bool = False,
    ):
        """Đẩy thời lượng tích lũy của các ứng dụng đang mở (mỗi kỳ heartbeat hoặc khi dừng Agent)."""
        now_m = self._mono()
        threshold = 1 if force else max(1, int(min_chunk_sec))
        for sess in self._active_apps.values():
            delta = max(0.0, now_m - sess["last_mono"])
            sess["last_mono"] = now_m
            sess["accum_sec"] += delta
            grp = sess["group"]
            self.group_used_sec[grp] = self.group_used_sec.get(grp, 0.0) + delta
            if sess["accum_sec"] >= threshold:
                dur = int(sess["accum_sec"])
                sess["accum_sec"] -= dur
                if dur >= 1 and on_stop:
                    on_stop(sess["exe"], dur)

    def enforce_once(
        self,
        policy: dict,
        locked: bool,
        used_today_min: int,
        group_used_min: dict[str, int] | None = None,
        now_local: dt.datetime | None = None,
        on_block: Callable[[dict, str], None] | None = None,
        on_stop: Callable[[str, int], None] | None = None,
        processes: list[dict] | None = None,
        on_start: Callable[[str], None] | None = None,
        daily_exhausted: bool = False,
    ) -> list[tuple[str, str]]:
        """Quét các tiến trình đang chạy, chặn tiến trình vi phạm và ghi nhận thời lượng dùng app."""
        now_local = now_local or dt.datetime.now()
        now_m = self._mono()
        eff_group_min = group_used_min if group_used_min is not None else self.group_used_min()
        blocked: list[tuple[str, str]] = []
        active_now: dict[str, dict] = {}

        if processes is not None:
            for pinfo in processes:
                name = pinfo.get("name") or ""
                exe_path = pinfo.get("exe") or ""
                allowed, reason, app = self.check_process(
                    policy, name, exe_path=exe_path, locked=locked,
                    used_today_min=used_today_min, group_used_min=eff_group_min,
                    now_local=now_local, daily_exhausted=daily_exhausted,
                )
                if app:
                    if not allowed:
                        if term := pinfo.get("terminate"):
                            term()
                        blocked.append((app["exe"], reason))
                        if on_block:
                            on_block(app, reason)
                    else:
                        active_now[app["exe"].lower()] = app
        else:
            import psutil

            for proc in psutil.process_iter(["pid", "name", "exe"]):
                try:
                    name = proc.info.get("name") or ""
                    exe_path = proc.info.get("exe") or ""
                    allowed, reason, app = self.check_process(
                        policy, name, exe_path=exe_path, locked=locked,
                        used_today_min=used_today_min, group_used_min=eff_group_min,
                        now_local=now_local, daily_exhausted=daily_exhausted,
                    )
                    if app:
                        if not allowed:
                            proc.terminate()
                            blocked.append((app["exe"], reason))
                            if on_block:
                                on_block(app, reason)
                        else:
                            active_now[app["exe"].lower()] = app
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue

        self._update_active_apps(active_now, now_m, on_stop, on_start=on_start)
        return blocked
