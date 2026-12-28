"""Lõi OGK-Agent (AgentRunner) và chế độ --console; vỏ Windows Service nằm ở win_service.py."""
import argparse
import asyncio
import ctypes
import datetime as dt
import inspect
import json
import os
from pathlib import Path
import secrets
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import certifi
import httpx
import psutil

from .app_controller import AppController
from .config import DEFAULT_DATA_DIR, DEFAULT_SERVER_URL, LOCAL_IPC_PORT
from .dns_proxy import DNSProxyServer, collect_blocked_domains, make_event_id
from .local_store import LocalStore
from .net_client import AgentNetClient, enroll_error_message
from .screen_time import ScreenTimeTracker, windows_idle_seconds, windows_session_locked
from .win_acl import harden_data_dir
from .win_conn import cut_connections
from .win_dns import WindowsDNSManager
from .win_session import launch_tray_in_active_session


TRAY_ALIVE_SEC = 10.0        # quá thời gian này không có nhịp từ giao diện của trẻ thì coi như mất
TRAY_RELAUNCH_SEC = 15.0     # chu kỳ service thử mở lại giao diện
TRAY_HUNG_SEC = 30.0         # giao diện còn sống nhưng im lặng: chờ chừng này rồi mới đóng và mở lại
PAUSE_MAX_MIN = 120          # tạm nghỉ của phụ huynh kéo dài tối đa 2 giờ
TRAY_GIVE_UP_SEC = 120.0     # không hiện lại được biểu tượng thì agent tự dừng (F5: không có chế độ ẩn)
CUT_WINDOW_SEC = 90.0        # sau khi luật đổi, trình duyệt còn nhớ IP cũ chừng 1 phút nên phải cắt lặp lại
DEFAULT_POLICY = {"daily_limit_min": 120, "web": {}, "apps": [], "safesearch": True, "exempt": []}


class _ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def _ws_header_kwarg(connect_fn) -> str:
    params = inspect.signature(connect_fn).parameters
    return "additional_headers" if "additional_headers" in params else "extra_headers"


def _is_ws_auth_error(exc: Exception) -> bool:
    """Chỉ lỗi xác thực mới cần xoay token; rớt mạng thông thường thì giữ nguyên token đang dùng."""
    status = getattr(getattr(exc, "response", None), "status_code", None) or getattr(exc, "status_code", None)
    code = getattr(getattr(exc, "rcvd", None), "code", None)
    return status in (401, 403) or code == 4401


def lock_os_screen(platform: str | None = None, lock_fn=None) -> bool:
    if lock_fn is not None:
        lock_fn()
        return True
    if (platform or sys.platform) == "win32":
        try:
            return bool(ctypes.windll.user32.LockWorkStation())
        except Exception:
            return False
    return False


def local_today(tz: dt.tzinfo | None) -> dt.date:
    """Ngày theo múi giờ gia đình, nên đổi múi giờ Windows không tạo ra ngày mới."""
    return dt.datetime.now(tz).date()


def _peer_pid(client_port: int, server_port: int) -> int | None:
    """PID của tiến trình đang giữ đầu kia của kết nối IPC."""
    for c in psutil.net_connections(kind="tcp4"):
        if c.laddr and c.raddr and c.laddr.port == client_port and c.raddr.port == server_port:
            return c.pid
    return None


class AgentRunner:
    def __init__(
        self,
        server_url: str = DEFAULT_SERVER_URL,
        data_dir=DEFAULT_DATA_DIR,
        dns_port: int = 53,
        ipc_port: int = LOCAL_IPC_PORT,
        manage_dns: bool = False,
        dns_manager: WindowsDNSManager | None = None,
        os_lock: bool = False,
        os_lock_fn=None,
        require_tray: bool = False,
        launch_tray_fn=launch_tray_in_active_session,
        hosts_fallback: bool = False,
        cut_connections_fn=cut_connections,
    ):
        self.data_dir = Path(data_dir)
        self.store = LocalStore(self.data_dir / "agent.db")
        eff_server = server_url
        if server_url == DEFAULT_SERVER_URL:
            saved_srv = self.store.get_kv("server_url")
            if saved_srv:
                eff_server = saved_srv
        self.net = AgentNetClient(eff_server, self.store)

        # require_tray=True khi chạy dạng Windows Service: thao tác chuột/phím và biểu tượng nằm ở phiên của trẻ
        self.require_tray = require_tray
        self._launch_tray = launch_tray_fn
        self._tray_mono: float | None = None
        self._tray_idle_sec = 0.0
        self._tray_missing_since: float | None = None
        self._tray_last_launch: float | None = None
        self._clock_drifted = False
        self._server_time_synced = False

        saved_tz = self.store.get_kv("tz_hours")
        tz = dt.timezone(dt.timedelta(hours=float(saved_tz))) if saved_tz else None
        today_iso = local_today(tz).isoformat()
        self._stash_foreign_day(today_iso)
        dstate = self.store.load_daily_state(today_iso)
        self.tracker = ScreenTimeTracker(initial_used_sec=dstate["used_sec"], idle_fn=self._idle_seconds)
        self.tracker.tz = tz
        self.tracker.current_day = dt.date.fromisoformat(today_iso)
        self.store.utc_now = self.tracker.now_utc_iso
        self.apps = AppController(initial_group_sec=dstate["group_sec"])
        self.locked = bool(dstate["locked"])
        self._locked_by_quota = bool(dstate["locked_by_quota"])
        self._locked_by_schedule = bool(dstate["locked_by_schedule"])
        self._schedule_override_slot: tuple[str, int] | None = None
        self.extra_min = int(dstate["extra_min"])

        self.ipc_token = self.store.get_kv("ipc_token") or secrets.token_hex(16)
        self.store.set_kv("ipc_token", self.ipc_token)
        # /shutdown cần thêm khóa này: chỉ nằm trong agent.db nên tài khoản trẻ không đọc được
        self.admin_token = self.store.get_kv("admin_token") or secrets.token_hex(16)
        self.store.set_kv("admin_token", self.admin_token)
        self._stop_lock = threading.Lock()
        self._stopped = False
        # Giao diện do service mở (PID, giờ tạo); lưu lại để service khởi động lại vẫn nhận ra giao diện đang chạy
        self._tray_procs: list[list[float]] = json.loads(self.store.get_kv("tray_procs") or "[]")
        # Tệp riêng để giao diện của trẻ đọc được khóa IPC mà không cần quyền đọc agent.db
        (self.data_dir / "ipc.token").write_text(self.ipc_token, encoding="ascii")
        harden_data_dir(self.data_dir)
        self.pending_acks: list[int] = []
        self._applied_cmd_ids: set[int] = set()
        self._pause_until = self._load_pause()
        self._alerts: list[dict] = []
        self._alert_seq = 0
        self._state_lock = threading.RLock()
        self.policy: dict = dict(DEFAULT_POLICY)
        self.stop_event = threading.Event()
        self.dns = DNSProxyServer(
            get_policy=lambda: self.policy,
            on_event=self._on_dns_event,
            get_runtime_state=self._dns_runtime_state,
            listen_port=dns_port,
            always_allow_hosts={self.net.server_host},
        )
        self.ipc_port = ipc_port
        self._ipc_srv: ThreadingHTTPServer | None = None
        self.manage_dns = manage_dns
        self.dns_manager = dns_manager if dns_manager is not None else WindowsDNSManager()
        self._dns_system_enabled = False
        self.hosts_fallback = hosts_fallback
        self._hosts_limit_active: bool | str | None = None
        self._last_net_snapshot = None
        self._cut_connections = cut_connections_fn
        self._cut_sig: str | None = None
        self._cut_until = 0.0
        self._cut_logged: tuple[int, int] | None = None
        self.dns_error = ""
        self._urgent_event_flush = threading.Event()
        self._win_ctrl_handler_ref = None
        self.os_lock = os_lock
        self._os_lock_fn = os_lock_fn

    @property
    def bound_ipc_port(self) -> int:
        return self._ipc_srv.server_address[1] if self._ipc_srv else self.ipc_port

    def _stash_foreign_day(self, today_iso: str):
        """Giữ lại bộ đếm của ngày khác: nếu ngày hiện tại chỉ là do chỉnh đồng hồ thì sẽ khôi phục sau."""
        raw = self.store.get_kv("daily_state")
        cur = json.loads(raw) if raw else {}
        if not cur.get("date") or cur["date"] == today_iso:
            return
        stash = self._load_stash()
        stash[cur["date"]] = cur
        back = stash.pop(today_iso, None)   # đồng hồ được chỉnh về ngày đã có bộ đếm: dùng tiếp ngay, không cần mạng
        self.store.set_kv("prev_daily_state", json.dumps(stash, ensure_ascii=False))
        self.store.set_kv("daily_state", json.dumps(back, ensure_ascii=False) if back else "")

    def _load_stash(self) -> dict[str, dict]:
        """Bộ đếm theo từng ngày {ngày: trạng thái}; bản cũ chỉ lưu đúng một trạng thái."""
        raw = self.store.get_kv("prev_daily_state")
        data = json.loads(raw) if raw else {}
        return {data["date"]: data} if "date" in data else data

    def _merge_stash(self, real_day: dt.date):
        """Đã biết ngày thật: cộng lại bộ đếm của hôm nay và thời gian đã dùng dưới các ngày giả."""
        real, last_sync = real_day.isoformat(), self.store.get_kv("last_sync_day")
        for day, st in self._load_stash().items():
            if day < real and not (last_sync and day < last_sync):
                continue   # ngày trước đó có thật, không tính vào hôm nay
            self.tracker.used_today_sec += float(st.get("used_sec", 0.0))
            for g, sec in (st.get("group_sec") or {}).items():
                self.apps.group_used_sec[g] = self.apps.group_used_sec.get(g, 0.0) + float(sec)
            if day == real:
                self.extra_min += int(st.get("extra_min", 0))
                self.tracker.current_day = real_day
                if st.get("locked"):
                    self.locked = True
                    self._locked_by_quota = bool(st.get("locked_by_quota"))
                    self._locked_by_schedule = bool(st.get("locked_by_schedule"))
        self.store.set_kv("prev_daily_state", "")
        self.store.set_kv("last_sync_day", real)

    def _sync_clock(self, server_time: str, tz_hours=None):
        """Neo đồng hồ theo máy chủ và khôi phục bộ đếm nếu ngày đang dùng là ngày giả."""
        if tz_hours is not None:
            self.store.set_kv("tz_hours", str(tz_hours))
            self.tracker.tz = dt.timezone(dt.timedelta(hours=float(tz_hours)))
        drifted = self.tracker.check_server_drift(server_time)
        if drifted and not self._clock_drifted:   # chỉ ghi một lần cho mỗi lần lệch, không lặp mỗi nhịp tim
            self.record_alert("clock_anomaly", subject="server_drift")
            self.store.enqueue_event(make_event_id(), "clock_anomaly", subject="server_drift")
        self._clock_drifted = drifted
        if not self.tracker.sync_server_time(server_time):
            return
        self._server_time_synced = True
        with self._state_lock:
            real_day = self.tracker.now_local().date()
            self._merge_stash(real_day)
            if real_day < self.tracker.current_day:
                self.tracker.current_day = real_day
            self._persist_daily_state()

    def _trusted_now(self) -> dt.datetime:
        return dt.datetime.fromisoformat(self.tracker.now_utc_iso())

    def _load_pause(self) -> dt.datetime | None:
        raw = self.store.get_kv("pause_until")
        return dt.datetime.fromisoformat(raw) if raw else None

    def _set_pause(self, until: dt.datetime | None):
        self._pause_until = until
        self.store.set_kv("pause_until", until.isoformat() if until else "")

    def pause_left_sec(self) -> int:
        """Số giây tạm nghỉ còn lại. Mốc nằm xa hơn 2 giờ là do đồng hồ bị chỉnh lùi nên không tính."""
        until = self._pause_until
        if until is None:
            return 0
        left = (until - self._trusted_now()).total_seconds()
        return int(left) if 0 < left <= PAUSE_MAX_MIN * 60 + 5 else 0

    def _start_pause(self, minutes: int):
        self._set_pause(self._trusted_now() + dt.timedelta(minutes=min(max(minutes, 1), PAUSE_MAX_MIN)))
        self.locked = self._locked_by_quota = self._locked_by_schedule = False
        self.tracker.cancel_grace()   # hết tạm nghỉ mà đã quá hạn mức thì vẫn có 60 giây lưu bài
        self.record_alert("paused", subject=f"{minutes}m")
        self._flush_os_dns_cache()
        print(f"[CMD] Phụ huynh cho tạm nghỉ {minutes} phút: dừng toàn bộ kiểm soát.")

    def _end_pause(self):
        self._set_pause(None)
        self.record_alert("resumed")
        self._flush_os_dns_cache()
        print("[OGK] Hết tạm nghỉ, luật được áp dụng trở lại.")

    def _paused_tick(self) -> bool:
        """Đang tạm nghỉ: chỉ tiến đồng hồ, không đếm giờ, không chặn, không ghi nhận ứng dụng."""
        with self._state_lock:
            if self._pause_until is None:
                return False
            if self.pause_left_sec() <= 0:
                self._end_pause()
                return False
            # «Khóa máy» đã kết thúc tạm nghỉ, nên cờ khóa còn lại chỉ do giảm giờ hoặc khôi phục bộ đếm
            self.locked = self._locked_by_quota = self._locked_by_schedule = False
        for etype, subj in self.tracker.tick(True, 0):
            if etype == "day_rollover":
                self._on_day_rollover()
            else:
                self.record_alert(etype, subject=subj)
                self.store.enqueue_event(make_event_id(), etype, subject=subj, policy_id=self.policy.get("version"))
        # Danh sách rỗng: chốt thời lượng các ứng dụng đang mở rồi ngừng theo dõi
        self.apps.enforce_once(self.policy, locked=False, used_today_min=0, processes=[], on_stop=self._on_app_stop)
        return True

    def _on_day_rollover(self):
        self.extra_min = 0
        self._schedule_override_slot = None
        self.apps.reset_daily()
        if self._locked_by_quota:
            self.locked = False
            self._locked_by_quota = False
        self._persist_daily_state()

    def _tray_alive(self) -> bool:
        return self._tray_mono is not None and time.monotonic() - self._tray_mono <= TRAY_ALIVE_SEC

    def _live_trays(self) -> list[psutil.Process]:
        """Các giao diện do service mở mà tiến trình vẫn còn, kể cả khi đang không trả lời."""
        live = []
        for pid, ctime in self._tray_procs:
            try:
                proc = psutil.Process(int(pid))
                if abs(proc.create_time() - ctime) < 1.0 and proc.status() != psutil.STATUS_ZOMBIE:
                    live.append(proc)
            except psutil.Error:
                pass
        return live

    def _close_hung_trays(self):
        for tray in self._live_trays():
            if tray.pid == os.getpid():
                continue
            try:
                procs = [*tray.children(recursive=True), tray]   # python.exe của .venv chạy qua một tiến trình con
            except psutil.Error:
                continue
            for proc in procs:
                try:
                    proc.kill()
                except psutil.Error:
                    pass

    def _idle_seconds(self) -> float | None:
        """Số giây em không thao tác; None là tạm thời không biết (vừa mất tín hiệu từ giao diện)."""
        if self.require_tray:   # service ở phiên 0 không tự đo được; chưa có giao diện nào báo về thì không tính giờ
            last = self._tray_mono
            if last is None:
                return float("inf")
            silent = time.monotonic() - last
            if silent <= TRAY_ALIVE_SEC:
                return self._tray_idle_sec
            if silent <= TRAY_ALIVE_SEC + TRAY_HUNG_SEC and self._live_trays():
                return self._tray_idle_sec + silent   # giao diện bị đứng một lúc: vẫn tính giờ theo lần báo cuối
            return None
        return float("inf") if windows_session_locked() else windows_idle_seconds()

    def _check_tray(self):
        """Service: giao diện mất thì mở lại; không mở lại được thì ghi sự kiện và tự dừng."""
        if not self.require_tray:
            return
        now_m = time.monotonic()
        if self._tray_alive():
            self._tray_missing_since = None
            return
        if self._tray_missing_since is None:
            self._tray_missing_since = now_m
        if self._tray_last_launch is not None and now_m - self._tray_last_launch < TRAY_RELAUNCH_SEC:
            return
        if self._live_trays():   # chưa bị tắt, chỉ im lặng: mở thêm ngay sẽ thành hai giao diện
            if now_m - self._tray_missing_since >= TRAY_GIVE_UP_SEC:
                self.stop_for_missing_icon()
                return
            if now_m - max(self._tray_missing_since, self._tray_last_launch or 0.0) < TRAY_HUNG_SEC:
                return
            self._close_hung_trays()
        self._tray_last_launch = now_m
        launched = self._launch_tray(self.data_dir)
        if isinstance(launched, int):
            self._remember_tray(launched)
        if launched == "no_session":
            self._tray_missing_since = None   # chưa ai đăng nhập thì chưa có gì để hiển thị
            return
        if now_m - self._tray_missing_since >= TRAY_GIVE_UP_SEC:
            self.stop_for_missing_icon()

    def _remember_tray(self, pid: int):
        try:
            self._tray_procs = [*self._tray_procs, [pid, psutil.Process(pid).create_time()]][-8:]
        except psutil.Error:
            return   # giao diện vừa mở đã thoát
        self.store.set_kv("tray_procs", json.dumps(self._tray_procs))

    def _is_own_tray(self, client_port: int) -> bool:
        """Chỉ tin báo cáo từ giao diện do chính service mở; ipc.token thì tài khoản trẻ cũng đọc được."""
        try:
            pid = _peer_pid(client_port, self.bound_ipc_port)
            if pid is None:
                return False
            proc = psutil.Process(pid)
            # python.exe của .venv trên Windows mở thêm một tiến trình con nên xét cả tiến trình cha
            seen = [(p.pid, p.create_time()) for p in (proc, *proc.parents())]
        except psutil.Error:
            return False
        return any(pid == t_pid and abs(ct - t_ct) < 1.0 for pid, ct in seen for t_pid, t_ct in self._tray_procs)

    def stop_for_missing_icon(self):
        print("[OGK] Không hiển thị được biểu tượng khay — agent tự dừng theo nguyên tắc không có chế độ ẩn.")
        self.store.enqueue_event(make_event_id(), "agent_stopped", subject="no_tray_icon")
        try:
            self.net.flush_events()
        except Exception as e:
            print(f"[OGK] Chưa gửi được sự kiện dừng, sẽ gửi ở lần chạy sau ({type(e).__name__}).")
        self.stop_event.set()

    def _persist_daily_state(self):
        self.store.save_daily_state(
            day_iso=self.tracker.current_day.isoformat(),
            used_sec=self.tracker.used_today_sec,
            extra_min=self.extra_min,
            locked=self.locked,
            locked_by_quota=self._locked_by_quota,
            group_sec=self.apps.group_used_sec,
            locked_by_schedule=self._locked_by_schedule,
        )

    def _base_daily_limit_min(self, now_local: dt.datetime | None = None) -> int:
        now_local = now_local or self.tracker.now_local()
        key = "weekend_limit_min" if now_local.weekday() >= 5 else "weekday_limit_min"
        return int(self.policy.get(key, self.policy.get("daily_limit_min", 0)))

    def _effective_daily_limit_min(self, now_local: dt.datetime | None = None) -> int:
        base = self._base_daily_limit_min(now_local)
        return max(0, base + self.extra_min) if base > 0 else 0

    def enforce_schedule_lock(self, now_local: dt.datetime | None = None) -> bool:
        """Khóa máy ngay (< 5s) khi ngoài khung giờ lịch tuần 7×48; tự mở khi quay lại khung giờ cho phép."""
        now_local = now_local or self.tracker.now_local()
        cur_slot_key = (now_local.date().isoformat(), now_local.hour * 2 + (now_local.minute // 30))
        slot_ok = self.apps.slot_allowed(self.policy, now_local)
        with self._state_lock:
            if not slot_ok and self._schedule_override_slot != cur_slot_key:
                if not self.locked:
                    self.locked = True
                    self._locked_by_schedule = True
                    self._locked_by_quota = False
                    self.record_alert("locked", subject="schedule")
                    self.store.enqueue_event(
                        make_event_id(), "locked", subject="schedule", policy_id=self.policy.get("version")
                    )
                    self._flush_os_dns_cache()
                    self._persist_daily_state()
                    if self.os_lock:
                        lock_os_screen(lock_fn=self._os_lock_fn)
                return True
            if slot_ok and self.locked and self._locked_by_schedule:
                self._schedule_override_slot = None
                base = self._base_daily_limit_min(now_local)
                tot_sec = max(0, (base + self.extra_min) * 60)
                if base > 0 and self.tracker.used_today_sec >= tot_sec:
                    self._locked_by_schedule = False
                    self._locked_by_quota = True
                else:
                    self.locked = False
                    self._locked_by_schedule = False
                self._persist_daily_state()
            return self.locked

    def _schedule_open(self, now_local: dt.datetime) -> bool:
        """Trong lịch tuần, hoặc phụ huynh vừa bấm «Mở khóa» cho đúng khung 30 phút này."""
        slot = (now_local.date().isoformat(), now_local.hour * 2 + (now_local.minute // 30))
        return self._schedule_override_slot == slot or self.apps.slot_allowed(self.policy, now_local)

    def _dns_runtime_state(self) -> dict:
        now_local = self.tracker.now_local()
        base = self._base_daily_limit_min(now_local)
        tot_sec = max(0, (base + self.extra_min) * 60)
        daily_exhausted = base > 0 and int(self.tracker.used_today_sec) >= tot_sec
        fun_blocked = not self._schedule_open(now_local)
        fun_grp = self.policy.get("groups", {}).get("fun")
        if fun_grp and not fun_blocked:
            hm = now_local.strftime("%H:%M")
            if fun_grp["days"][now_local.weekday()] != "1" or not (fun_grp["start"] <= hm < fun_grp["end"]):
                fun_blocked = True
            else:
                flim = fun_grp.get("limit_min", 0)
                fused = int(self.apps.group_used_sec.get("fun", 0.0) // 60)
                if flim > 0 and fused >= flim:
                    fun_blocked = True
        return {
            "paused": self.pause_left_sec() > 0,
            "locked": self.locked,
            "daily_exhausted": daily_exhausted,
            "fun_blocked": fun_blocked,
        }

    def _sync_hosts_blocklist(self):
        """Tệp hosts chỉ là dự phòng khi DNS proxy KHÔNG điều khiển được DNS hệ thống.

        Windows tra hosts trước DNS, nên nếu ghi cả hai thì proxy không thấy truy vấn: mất thông báo lý do chặn,
        báo cáo đếm thiếu, và trang vẫn bị chặn sau khi phụ huynh đã cộng giờ.
        """
        if not (self.manage_dns or self.hosts_fallback):
            return
        if self._dns_system_enabled:
            clear_fn = getattr(self.dns_manager, "clear_hosts", None)
            if callable(clear_fn):
                clear_fn()
            return
        sync_fn = getattr(self.dns_manager, "sync_hosts", None)
        if callable(sync_fn):
            try:
                rstate = self._dns_runtime_state()
                blocked = collect_blocked_domains(self.policy, self.dns.catalog, runtime_state=rstate)
                sync_fn(blocked)
            except Exception:
                pass

    def _refresh_hosts_if_limit_changed(self):
        if self._dns_system_enabled or not (self.manage_dns or self.hosts_fallback):
            return
        st = self._dns_runtime_state()
        active = "paused" if st.get("paused") else bool(st["daily_exhausted"] or st["fun_blocked"])
        if active != self._hosts_limit_active:
            self._hosts_limit_active = active
            self._sync_hosts_blocklist()

    def _apply_system_dns(self):
        """Trỏ DNS Windows về proxy và nạp lại DNS gốc làm upstream."""
        try:
            if getattr(self.dns, "ipv6_active", False):
                try:
                    self.dns_manager.enable(enable_ipv6=True)
                except TypeError:
                    self.dns_manager.enable()
            else:
                self.dns_manager.enable()
            self._dns_system_enabled = True
            self.dns_error = ""
            get_up = getattr(self.dns_manager, "get_saved_upstreams", None)
            if callable(get_up):
                saved_upstreams = get_up()
                if isinstance(saved_upstreams, list) and saved_upstreams:
                    self.dns.set_upstream_servers(saved_upstreams)
        except Exception as e:
            self._dns_system_enabled = False
            self.dns_error = str(e)
            print(f"[DNS] Không thể bật DNS hệ thống: {e}")
        self._sync_hosts_blocklist()

    def _reapply_dns_if_network_changed(self):
        """Card mạng mới (cắm dây LAN, USB tethering...) chưa trỏ về proxy thì áp lại DNS."""
        snap_fn = getattr(self.dns_manager, "network_snapshot", None)
        snap = snap_fn() if callable(snap_fn) else None
        if not isinstance(snap, tuple):
            self._last_net_snapshot = None
            return
        if snap != self._last_net_snapshot:   # chỉ thử lại khi tình trạng mạng thay đổi, tránh gọi PowerShell liên tục
            self._last_net_snapshot = snap
            print("[DNS] Phát hiện card mạng chưa được lọc — đang áp lại DNS.")
            self._apply_system_dns()

    def _cut_stale_connections(self):
        """Luật vừa đổi (hết tạm nghỉ, hết giờ, khóa máy, chặn trang): ngắt kết nối cũ tới các trang nay bị chặn."""
        if not self.manage_dns:
            return
        st = self._dns_runtime_state()
        sig = json.dumps([st, [self.policy.get(k) for k in ("web", "custom_block", "exempt")]], sort_keys=True)
        now_m = time.monotonic()
        just_changed = sig != self._cut_sig
        if just_changed:
            self._cut_sig = sig
            self._cut_until = now_m + CUT_WINDOW_SEC
            self._cut_logged = None
        if st["paused"] or now_m >= self._cut_until:
            return

        def should_cut(ip: str) -> bool:
            verdict = self.dns.ip_verdict(ip)
            # IP dùng chung với trang được phép: chỉ cắt đúng một lần để trang đó tự nối lại được
            return verdict == "block" or (verdict == "shared" and just_changed)

        try:
            cut, failed, v6 = self._cut_connections(should_cut)
        except Exception as e:   # không để lỗi ở đây làm dừng vòng lặp áp luật
            print(f"[NET] Không kiểm tra được kết nối cũ: {type(e).__name__}: {e}")
            self._cut_until = 0.0
            return
        if cut:
            print(f"[NET] Đã ngắt {cut} kết nối cũ tới trang vừa bị chặn.")
        if (failed or v6) and self._cut_logged != (failed, v6):
            self._cut_logged = (failed, v6)
            print(f"[NET] Chưa ngắt được: {failed} kết nối lỗi, {v6} kết nối IPv6 (Windows không hỗ trợ).")

    def _flush_os_dns_cache(self):
        if not self.manage_dns:
            return
        flush_fn = getattr(self.dns_manager, "flush_cache", None)
        if callable(flush_fn):
            try:
                flush_fn()
            except Exception:
                pass

    def sync_policy_now(self) -> bool:
        try:
            new_pol = self.net.fetch_and_verify_policy()
        except Exception:
            return False
        if new_pol:
            web_changed = False
            with self._state_lock:
                old_pol = self.policy or {}
                for k in ("web", "custom_block", "exempt", "safesearch"):
                    if old_pol.get(k) != new_pol.get(k):
                        web_changed = True
                        break
                if old_pol.get("schedule_matrix") != new_pol.get("schedule_matrix"):
                    self._schedule_override_slot = None
                self.policy = new_pol
            if web_changed:
                self._sync_hosts_blocklist()
                self._flush_os_dns_cache()
            return True
        return False

    def _apply_offline_policy(self):
        """Mất kết nối: giữ chính sách đã lưu; quá N ngày thì fail-open về mặc định (hoặc giữ nguyên nếu fail-closed)."""
        pol, status = self.net.get_effective_policy()
        if status == "expired_fail_open" and self.policy.get("version"):
            self.policy = dict(DEFAULT_POLICY)
            self._sync_hosts_blocklist()
            self._flush_os_dns_cache()

    def record_alert(self, kind: str, subject: str = "", detail: str = ""):
        with self._state_lock:
            self._alert_seq += 1
            self._alerts.append({
                "id": self._alert_seq,
                "kind": kind,
                "subject": subject,
                "detail": detail,
                "ts": self.tracker.now_local().strftime("%H:%M:%S"),
            })
            if len(self._alerts) > 20:
                self._alerts = self._alerts[-20:]

    def get_recent_alerts(self, limit: int = 10) -> list[dict]:
        with self._state_lock:
            return list(self._alerts[-limit:])

    def _on_dns_event(self, ev_type: str, subject: str, detail: str):
        self.store.enqueue_event(make_event_id(), ev_type, subject=subject, policy_id=self.policy.get("version"))
        if ev_type == "blocked_domain":
            self.record_alert("blocked_domain", subject=subject, detail=detail)
            self._urgent_event_flush.set()

    def _on_app_start(self, exe: str):
        self.store.enqueue_event(
            make_event_id(),
            "app_start",
            subject=exe,
            duration_sec=0,
            policy_id=self.policy.get("version"),
        )

    def _on_app_stop(self, exe: str, duration_sec: int):
        self.store.enqueue_event(
            make_event_id(),
            "app_stop",
            subject=exe,
            duration_sec=duration_sec,
            policy_id=self.policy.get("version"),
        )

    def _start_ipc(self):
        runner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                return

            def do_GET(self):
                if self.headers.get("X-IPC-Token") != runner.ipc_token:
                    self.send_response(403)
                    self.end_headers()
                    return
                if self.path == "/status":
                    used_sec = int(runner.tracker.used_today_sec)
                    dns_p = runner.dns.bound_port
                    dns_sys = bool(dns_p == 53 and (runner._dns_system_enabled if sys.platform == "win32" else True))
                    lock_reason = (
                        "quota"
                        if runner._locked_by_quota
                        else ("schedule" if runner._locked_by_schedule else ("parent" if runner.locked else ""))
                    )
                    body = json.dumps({
                        "used_sec": used_sec,
                        "used_min": used_sec // 60,
                        "daily_limit_min": runner._effective_daily_limit_min(),
                        "base_daily_limit_min": runner._base_daily_limit_min(),
                        "extra_min": runner.extra_min,
                        "group_used_min": runner.apps.group_used_min(),
                        "locked": runner.locked,
                        "pause_left_sec": runner.pause_left_sec(),
                        "lock_reason": lock_reason,
                        "owner_note": runner.policy.get("owner_note", "Do phụ huynh đặt"),
                        "policy_version": runner.policy.get("version", 0),
                        "queued": len(runner.store.peek_events(200)),
                        "dns_port": dns_p,
                        "dns_system_active": dns_sys,
                        "dns_error": runner.dns_error,
                        "manage_dns": runner.manage_dns,
                        "auth_revoked": bool(runner.net.auth_revoked),
                        "alerts": runner.get_recent_alerts(10),
                    }).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/report":
                    rep = runner.net.get_my_report()
                    if rep is None:
                        rep = {
                            "offline": True,
                            "used_today": int(runner.tracker.used_today_sec // 60),
                            "daily_limit_min": runner._effective_daily_limit_min(),
                            "top": [],
                            "top_domains": [],
                            "week": [],
                            "blocked_apps": 0,
                            "blocked_domains": 0,
                        }
                    else:
                        rep = {**rep, "offline": False}
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(rep).encode())
                elif self.path == "/audit":
                    items = runner.net.get_my_audit()
                    payload = {"offline": items is None, "items": items or []}
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(payload).encode())
                elif self.path == "/requests":
                    items = runner.net.get_my_requests()
                    payload = {"offline": items is None, "items": items or []}
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps(payload, ensure_ascii=False).encode())
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):
                if self.headers.get("X-IPC-Token") != runner.ipc_token:
                    self.send_response(403)
                    self.end_headers()
                    return
                ln = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(ln) or b"{}")
                if self.path == "/tray":
                    if runner.require_tray and runner._is_own_tray(self.client_address[1]):
                        runner._tray_idle_sec = float("inf") if data.get("session_locked") else float(data.get("idle_sec", 0.0))
                        runner._tray_mono = time.monotonic() if data.get("icon_visible") else None
                    self.send_response(204)
                    self.end_headers()
                elif self.path == "/request":
                    res, err = runner.net.send_request_with_error(
                        data.get("kind", "more_time"),
                        data.get("reason", ""),
                        subject=data.get("subject", ""),
                        minutes=int(data.get("minutes", 0)),
                    )
                    self.send_response(200 if res else 502)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    payload = {"ok": bool(res), **(res or {})}
                    if err:
                        payload["error"] = err
                    self.wfile.write(json.dumps(payload, ensure_ascii=False).encode())
                elif self.path == "/re-enroll":
                    ok, msg = runner.re_enroll(str(data.get("code", "")))
                    self.send_response(200 if ok else 400)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(json.dumps({"ok": ok, "message" if ok else "error": msg}, ensure_ascii=False).encode())
                elif self.path == "/shutdown":
                    if not secrets.compare_digest(self.headers.get("X-Admin-Token", ""), runner.admin_token):
                        self.send_response(403)
                        self.end_headers()
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"ok":true}')
                    runner.stop_event.set()

                    def _delayed_stop():
                        time.sleep(0.1)
                        runner.stop()

                    threading.Thread(target=_delayed_stop, daemon=True).start()
                else:
                    self.send_response(404)
                    self.end_headers()

        self._ipc_srv = _ReusableHTTPServer(("127.0.0.1", self.ipc_port), Handler)
        threading.Thread(target=self._ipc_srv.serve_forever, daemon=True).start()

    def re_enroll(self, code: str) -> tuple[bool, str]:
        """Ghép đôi lại từ màn hình khóa. Chỉ khi thiết bị đã bị thu hồi, và chỉ mở khóa sau khi máy chủ nhận mã mới."""
        if not self.net.auth_revoked:
            return False, "Máy vẫn đang được ghép đôi, không cần ghép lại."
        code = code.strip().upper()
        if len(code) != 8:
            return False, "Mã ghép đôi gồm 8 ký tự."
        with self._state_lock:
            try:
                res = self.net.re_enroll(code)
            except httpx.HTTPError as e:
                return False, enroll_error_message(e, self.net.server_url)
            self.store.clear_child_data()
            self.dns.forget_resolved()
            self.locked = self._locked_by_quota = self._locked_by_schedule = False
            self._schedule_override_slot = None
            self._set_pause(None)
            self.extra_min = 0
            self.tracker.reset_today()
            self.apps.reset_daily()
            # CSDL máy chủ có thể đã làm mới: mã lệnh và phiên bản chính sách đếm lại từ đầu
            self._applied_cmd_ids.clear()
            self.pending_acks.clear()
            self.policy = dict(DEFAULT_POLICY)
            self._persist_daily_state()
        if not self.sync_policy_now():   # nhịp tim kế tiếp sẽ tải lại
            print("[OGK] Đã ghép đôi lại nhưng chưa tải được chính sách mới.")
        self._sync_hosts_blocklist()
        self._flush_os_dns_cache()
        self.enforce_schedule_lock()   # ngoài khung giờ của chính sách mới thì vẫn khóa
        return True, f"Đã ghép đôi với hồ sơ {res.get('child_name', '')}."

    def _apply_command(self, cmd: dict):
        with self._state_lock:
            ctype = cmd.get("type")
            if ctype == "sync_policy":
                self.sync_policy_now()
                return

            cid = cmd.get("cmd_id")
            if cid is not None:
                cid_int = int(cid)
                if cid_int in self._applied_cmd_ids:
                    return
                self._applied_cmd_ids.add(cid_int)
                self.pending_acks.append(cid_int)

            if ctype == "pause":
                self._start_pause(int(cmd.get("minutes") or PAUSE_MAX_MIN))
            elif ctype == "resume":
                if self._pause_until is not None:
                    self._end_pause()
            elif ctype == "lock":
                self._set_pause(None)
                self.locked = True
                self._locked_by_quota = False
                self._locked_by_schedule = False
                self._schedule_override_slot = None
                self.record_alert("locked", subject="parent_lock")
                self._flush_os_dns_cache()
                print("[CMD] Đã khóa máy theo lệnh phụ huynh.")
                if self.os_lock:
                    lock_os_screen(lock_fn=self._os_lock_fn)
            elif ctype == "unlock":
                self.locked = False
                self._locked_by_quota = False
                self._locked_by_schedule = False
                now_l = self.tracker.now_local()
                if not self.apps.slot_allowed(self.policy, now_l):
                    self._schedule_override_slot = (now_l.date().isoformat(), now_l.hour * 2 + (now_l.minute // 30))
                print("[CMD] Đã mở khóa máy theo lệnh phụ huynh.")
            elif ctype == "add_time":
                mins = int(cmd.get("minutes", 0))
                self.extra_min += mins
                base_lim = self._base_daily_limit_min()
                total_sec = max(0, (base_lim + self.extra_min) * 60)
                print(f"[CMD] Đã cộng thêm {mins} phút.")
                if self._locked_by_quota and (base_lim <= 0 or self.tracker.used_today_sec < total_sec):
                    self.locked = False
                    self._locked_by_quota = False
                    print("[CMD] Đã tự mở khóa vì đủ hạn mức mới.")
            elif ctype == "sub_time":
                mins = max(0, int(cmd.get("minutes", 0)))
                base_lim = self._base_daily_limit_min()
                self.extra_min = max(-base_lim, self.extra_min - mins) if base_lim > 0 else self.extra_min - mins
                self.record_alert("time_reduced", subject=f"{mins}m")
                print(f"[CMD] Đã giảm {mins} phút hôm nay.")
                total_sec = max(0, (base_lim + self.extra_min) * 60)
                if base_lim > 0 and self.tracker.used_today_sec >= total_sec and not self.locked:
                    self.locked = True
                    self._locked_by_quota = True
                    self._locked_by_schedule = False
                    self.record_alert("locked", subject="daily_limit")
                    self.store.enqueue_event(
                        make_event_id(), "locked", subject="daily_limit", policy_id=self.policy.get("version")
                    )
                    self._flush_os_dns_cache()
                    if self.os_lock:
                        lock_os_screen(lock_fn=self._os_lock_fn)
            elif ctype == "wipe_local":
                self.store.wipe_local()
                self.dns.forget_resolved()
                self.tracker.used_today_sec = 0.0
                self.extra_min = 0
                self.apps.reset_daily()
            self._persist_daily_state()

    def _ws_thread(self):
        import websockets

        async def run_ws():
            ssl_ctx = self.net.verify_tls if isinstance(self.net.verify_tls, ssl.SSLContext) else None
            ws_url = self.net.server_url.replace("http://", "ws://").replace("https://", "wss://") + "/ws/device"
            hdr_key = _ws_header_kwarg(websockets.connect)
            if ssl_ctx is None and ws_url.startswith("wss://"):
                # Dùng cùng bộ CA với httpx: kho chứng chỉ Windows có thể chưa nạp CA gốc của Let's Encrypt
                ssl_ctx = ssl.create_default_context(cafile=certifi.where())
            tls_kw = {"ssl": ssl_ctx} if ssl_ctx else {}
            while not self.stop_event.is_set():
                tok = self.store.get_kv("access_token")
                if not tok:
                    await asyncio.sleep(5)
                    continue
                try:
                    async with websockets.connect(ws_url, **{hdr_key: {"Authorization": f"Bearer {tok}"}}, **tls_kw) as ws:
                        print(f"[WS] Đã kết nối realtime tới {ws_url}")
                        while not self.stop_event.is_set():
                            try:
                                raw = await asyncio.wait_for(ws.recv(), timeout=30)
                            except asyncio.TimeoutError:
                                await ws.ping()
                                continue
                            msg = json.loads(raw)
                            self._apply_command(msg)
                            if "cmd_id" in msg:
                                await ws.send(json.dumps({"ack": msg["cmd_id"]}))
                except Exception as e:
                    print(f"[WS] Mất kết nối ({type(e).__name__}: {e}), thử lại sau 3s...")
                    if _is_ws_auth_error(e):
                        self.net.refresh_access_token(stale_token=tok)
                    await asyncio.sleep(3)

        asyncio.run(run_ws())

    def _restore_dns_safe(self):
        if self.hosts_fallback:
            self.dns_manager.clear_hosts()
        if not self.manage_dns:
            return
        try:
            self.dns_manager.restore()
        except Exception as e:
            print(f"[DNS] Không thể khôi phục DNS hệ thống: {e}")

    def _register_win_console_cleanup(self):
        if sys.platform != "win32" or self._win_ctrl_handler_ref is not None:
            return
        try:
            handler_t = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_uint)

            def _on_ctrl(ctrl_type: int) -> bool:
                if ctrl_type in (0, 1, 2, 5, 6):  # CTRL_C, BREAK, CLOSE, LOGOFF, SHUTDOWN
                    self.stop_event.set()
                    if self.manage_dns:
                        det = getattr(self.dns_manager, "restore_detached", None)
                        if callable(det):
                            try:
                                det()
                            except Exception:
                                self._restore_dns_safe()
                        else:
                            self._restore_dns_safe()
                return False

            self._win_ctrl_handler_ref = handler_t(_on_ctrl)
            ctypes.windll.kernel32.SetConsoleCtrlHandler(self._win_ctrl_handler_ref, True)
        except Exception:
            self._win_ctrl_handler_ref = None

    def run_forever(self):
        try:
            self._register_win_console_cleanup()
            self._start_ipc()
            if not self.sync_policy_now():
                pol, status = self.net.get_effective_policy()
                if pol:
                    self.policy = pol
                elif status == "bad_signature":
                    print("[OGK] CẢNH BÁO: chính sách lưu trên máy sai chữ ký nên bị từ chối, tạm dùng luật mặc định.")
                    self.record_alert("policy_rejected")
            dns_started = False
            try:
                self.dns.start()
                dns_started = True
            except OSError as e:
                self.dns_error = f"Không bind được cổng DNS {self.dns.listen_port}: {e}"
                print(f"[DNS] {self.dns_error}")
            if self.manage_dns and dns_started:
                self._apply_system_dns()
            elif self.manage_dns or self.hosts_fallback:
                self._sync_hosts_blocklist()
            threading.Thread(target=self._ws_thread, daemon=True).start()

            last_net_check = time.monotonic()
            last_hb = time.monotonic() - 60.0  # Gửi heartbeat ngay vòng lặp đầu tiên
            last_persist = time.monotonic()
            last_urgent_flush = time.monotonic() - 10.0
            while not self.stop_event.is_set():
                now_local = self.tracker.now_local()
                self._check_tray()
                paused = self._paused_tick()
                if not paused:
                    self.enforce_schedule_lock(now_local)
                base_lim = self._base_daily_limit_min(now_local)
                evs = [] if paused else self.tracker.tick(self.locked, base_lim, self.extra_min)
                for etype, subj in evs:
                    if etype == "day_rollover":
                        self._on_day_rollover()
                        continue
                    if etype == "locked":
                        self.locked = True
                        self._locked_by_quota = True
                        self._locked_by_schedule = False
                        self._flush_os_dns_cache()
                        self._persist_daily_state()
                        if self.os_lock:
                            lock_os_screen(lock_fn=self._os_lock_fn)
                    if etype in ("quota_warning", "locked", "clock_anomaly"):
                        self.record_alert(etype, subject=subj)
                    self.store.enqueue_event(make_event_id(), etype, subject=subj, policy_id=self.policy.get("version"))

                if self.tracker.eye_rest_due(bool(self.policy.get("eye_rest", False))):
                    self.record_alert("eye_rest")   # chỉ nhắc trên máy, không gửi lên máy chủ (NT2)

                eff_lim = max(0, base_lim + self.extra_min) if base_lim > 0 else 0
                eff_policy = {
                    **self.policy,
                    "daily_limit_min": eff_lim,
                }
                if self._schedule_open(now_local):
                    eff_policy["schedule_matrix"] = None
                self._refresh_hosts_if_limit_changed()
                daily_exhausted = base_lim > 0 and self.tracker.used_today_sec >= eff_lim * 60
                def _on_app_block(app, reason):
                    self.store.enqueue_event(
                        make_event_id(), "blocked_app", subject=app["exe"], policy_id=self.policy.get("version")
                    )
                    self.record_alert("blocked_app", subject=app["exe"], detail=reason)

                if not paused:
                    self.apps.enforce_once(
                        eff_policy,
                        locked=self.locked,
                        used_today_min=int(self.tracker.used_today_sec // 60),
                        now_local=now_local,
                        on_block=_on_app_block,
                        on_stop=self._on_app_stop,
                        on_start=self._on_app_start,
                        daily_exhausted=daily_exhausted,
                    )

                self._cut_stale_connections()

                now_m = time.monotonic()
                if self.manage_dns and dns_started and now_m - last_net_check >= 15.0:
                    last_net_check = now_m
                    self._reapply_dns_if_network_changed()
                if now_m - last_persist >= 10.0:
                    last_persist = now_m
                    self._persist_daily_state()

                if self._urgent_event_flush.is_set() and now_m - last_urgent_flush >= 2.0 and now_m - last_hb >= 2.0:
                    self._urgent_event_flush.clear()
                    last_urgent_flush = now_m
                    try:
                        self.net.flush_events()
                    except Exception:
                        pass

                if now_m - last_hb >= 20.0:
                    last_hb = now_m
                    self.apps.flush_running_apps(self._on_app_stop, min_chunk_sec=60)
                    acks_snapshot = list(self.pending_acks)
                    hb = self.net.heartbeat(
                        self.policy.get("version", 0),
                        int(self.tracker.used_today_sec),
                        "LOCKED" if self.locked else "ALLOWED",
                        acks_snapshot,
                    )
                    if hb:
                        for ack_id in acks_snapshot:
                            if ack_id in self.pending_acks:
                                self.pending_acks.remove(ack_id)
                        self._sync_clock(hb.get("server_time", ""), hb.get("tz_hours"))
                        self.store.touch_policy()   # sau khi neo đồng hồ, để mốc ghi theo giờ máy chủ
                        if hb.get("latest_policy_version", 0) > self.policy.get("version", 0):
                            self.sync_policy_now()
                        for cmd in hb.get("commands", []):
                            self._apply_command(cmd)
                        self.net.flush_events()
                    else:
                        self._apply_offline_policy()

                time.sleep(2.0)
        finally:
            self._restore_dns_safe()

    def stop(self):
        with self._stop_lock:   # /shutdown và vỏ service có thể cùng gọi
            if self._stopped:
                return
            self._stopped = True
            self._stop_once()

    def _stop_once(self):
        self.stop_event.set()
        self.apps.flush_running_apps(self._on_app_stop, force=True)
        self._persist_daily_state()
        self._restore_dns_safe()
        self.dns.stop()
        if self._ipc_srv:
            self._ipc_srv.shutdown()
        self.store.close()


def main():
    p = argparse.ArgumentParser(description="OGK-Agent (Console)")
    p.add_argument("--console", action="store_true", help="Chạy trực tiếp trên terminal để demo/test")
    p.add_argument("--enroll", help="Ghép đôi thiết bị bằng mã 8 ký tự rồi thoát")
    p.add_argument("--server", default=DEFAULT_SERVER_URL)
    p.add_argument("--dns-port", type=int, default=53)
    p.add_argument("--manage-dns", action="store_true", help="Tự động trỏ DNS hệ thống Windows về 127.0.0.1 khi chạy --console")
    p.add_argument("--os-lock", action="store_true", help="Khóa luôn phiên Windows (LockWorkStation) khi phụ huynh bấm khóa máy")
    p.add_argument("--reset-dns", action="store_true", help="Khôi phục DNS hệ thống Windows về cài đặt gốc/DHCP rồi thoát")
    args = p.parse_args()

    if args.reset_dns:
        WindowsDNSManager().restore(force=True)
        return

    if args.enroll:
        store = LocalStore(DEFAULT_DATA_DIR / "agent.db")
        net = AgentNetClient(args.server, store)
        try:
            res = net.enroll(args.enroll, fingerprint=f"win-{sys.platform}")
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 400:
                print("[OGK] Ghép đôi thất bại: Mã ghép đôi không hợp lệ, đã được sử dụng hoặc đã quá hạn 10 phút.", file=sys.stderr)
            elif e.response.status_code == 429:
                print("[OGK] Ghép đôi thất bại: Thử quá nhiều lần, vui lòng đợi ít phút rồi thử lại.", file=sys.stderr)
            else:
                print(f"[OGK] Ghép đôi thất bại (HTTP {e.response.status_code}).", file=sys.stderr)
            store.close()
            sys.exit(1)
        except httpx.RequestError:
            print(f"[OGK] Không kết nối được tới máy chủ {args.server}. Hãy kiểm tra Server đã bật chưa.", file=sys.stderr)
            store.close()
            sys.exit(1)
        print("Ghép đôi thành công:", res["child_name"], "device_id=", res["device_id"])
        store.close()
        return

    if args.console:
        r = AgentRunner(
            server_url=args.server,
            dns_port=args.dns_port,
            manage_dns=args.manage_dns,
            os_lock=(args.os_lock or os.getenv("OGK_OS_LOCK") == "1"),
        )
        try:
            r.run_forever()
        except OSError:
            print(
                "[OGK] Dịch vụ Agent đã đang chạy trên cổng IPC. "
                "Hãy dùng 'python -m agent.start' hoặc 'python -m agent.tray_ui' để mở giao diện, "
                "hoặc tắt tiến trình cũ trước.",
                file=sys.stderr,
            )
            r.store.close()
            return
        except KeyboardInterrupt:
            r.stop()
        return

    p.error("Hãy chọn --console, --enroll hoặc --reset-dns. Để chạy dạng Windows Service, dùng scripts/ogk_service.ps1.")


if __name__ == "__main__":
    main()
