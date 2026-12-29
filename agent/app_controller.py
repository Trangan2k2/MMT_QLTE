"""Bộ kiểm soát ứng dụng theo danh sách cho phép/chặn, mã băm SHA-256 và đếm thời lượng (F2, NT4)."""
import datetime as dt
import hashlib
import os
import re
import sys
import time
from typing import Callable


def file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


_SYSTEM_USERS = {"system", "local service", "network service"}


def _win_norm(path: str) -> str:
    return path.replace("/", "\\").rstrip("\\").lower()


def _under(path: str, folder: str) -> bool:
    return bool(folder) and path.startswith(_win_norm(folder) + "\\")


def is_protected_process(exe_path: str, username: str | None, own_dirs: tuple[str, ...] | None = None) -> bool:
    """Tiến trình không bao giờ bị đóng ở chế độ «chỉ cho phép»: của Windows, của tài khoản hệ thống, của chính agent.

    Không đọc được đường dẫn hoặc chủ tiến trình thì coi là được bảo vệ, để không đóng nhầm.
    """
    if not exe_path or not username:
        return True
    user = username.replace("/", "\\").rsplit("\\", 1)[-1].lower()
    if user in _SYSTEM_USERS or user.startswith(("dwm-", "umfd-")):
        return True
    p = _win_norm(exe_path)
    windir = os.getenv("SystemRoot", r"C:\Windows")
    if _under(p, windir):
        # Các thư mục con này tài khoản thường ghi được, nên không miễn trừ để tránh chép game vào đó
        writable = ("temp", "tasks", "tracing", r"system32\tasks", r"system32\spool\drivers\color")
        return not any(_under(p, windir + "\\" + w) for w in writable)
    prog = (os.getenv("ProgramFiles", r"C:\Program Files"), os.getenv("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    system_dirs = [f"{d}\\{sub}" for d in prog for sub in ("Windows Defender", r"Microsoft\EdgeWebView")]
    system_dirs.append(os.getenv("ProgramData", r"C:\ProgramData") + r"\Microsoft\Windows Defender")
    if own_dirs is None:
        own_dirs = (sys.prefix, sys.base_prefix, os.path.dirname(sys.executable))
    return any(_under(p, d) for d in (*system_dirs, *own_dirs))


def _username(proc) -> str | None:
    try:
        return proc.username()
    except Exception:   # thiếu quyền hoặc tiến trình vừa thoát
        return None


def _safe_name(name: str) -> str:   # cùng quy tắc với tên gửi lên máy chủ: «Riot Client.exe» -> «Riot_Client.exe»
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name)[:60]


class AppController:
    def __init__(
        self,
        monotonic_fn: Callable[[], float] = time.monotonic,
        initial_group_sec: dict[str, float] | None = None,
    ):
        self._hash_cache: dict[tuple[str, int, int], str] = {}
        self._mono = monotonic_fn
        self._active_apps: dict[str, dict] = {}
        self._unlisted_seen: dict[str, float] = {}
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

    def _should_report(self, app: dict, reason: str, now_m: float) -> bool:
        """Ứng dụng ngoài danh sách có thể tự mở lại liên tục: mỗi tên chỉ báo một lần trong 60 giây."""
        if reason != "not_allowed":
            return True
        key = app["exe"].lower()
        if now_m - self._unlisted_seen.get(key, float("-inf")) < 60:
            return False
        self._unlisted_seen[key] = now_m
        return True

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
            if a.get("exe", "").lower() in (pname, _safe_name(pname)):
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
        protected_fn: Callable[[], bool] = lambda: True,
    ) -> tuple[bool, str, dict | None]:
        """Trả về (allowed, reason_code, matched_app)."""
        now_local = now_local or dt.datetime.now()
        h = exe_hash or self.get_exe_hash(exe_path)
        app = self.match_app(policy, proc_name, h)
        if not app:
            if policy.get("app_mode") == "allowlist" and not protected_fn():
                return False, "not_allowed", {"name": proc_name, "exe": _safe_name(proc_name), "group": "other"}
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
                    protected_fn=lambda: is_protected_process(exe_path, pinfo.get("username")),
                )
                if app:
                    if not allowed:
                        if term := pinfo.get("terminate"):
                            term()
                        blocked.append((app["exe"], reason))
                        if on_block and self._should_report(app, reason, now_m):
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
                        # Chỉ áp trên Windows: ở hệ điều hành khác không nhận ra được tiến trình hệ thống
                        protected_fn=lambda: sys.platform != "win32" or is_protected_process(exe_path, _username(proc)),
                    )
                    if app:
                        if not allowed:
                            proc.terminate()
                            blocked.append((app["exe"], reason))
                            if on_block and self._should_report(app, reason, now_m):
                                on_block(app, reason)
                        else:
                            active_now[app["exe"].lower()] = app
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue

        self._update_active_apps(active_now, now_m, on_stop, on_start=on_start)
        return blocked
