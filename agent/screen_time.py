"""Bộ đếm thời gian dùng máy dùng đồng hồ đơn điệu (monotonic) và phát hiện chỉnh đồng hồ hệ thống."""
import ctypes
import datetime as dt
import sys
import time
from typing import Callable


def calc_idle_millis_u32(tick_u32: int, last_dw_time_u32: int) -> int:
    """Tính thời gian nghỉ (ms) theo số học không dấu 32-bit, chống tràn mốc 24.8 & 49.7 ngày."""
    return (int(tick_u32) - int(last_dw_time_u32)) & 0xFFFFFFFF


def windows_session_locked() -> bool:
    """True khi màn hình đang khóa (Win+L): không mở được input desktop của phiên người dùng."""
    if sys.platform != "win32":
        return False
    u32 = ctypes.windll.user32
    u32.OpenInputDesktop.restype = ctypes.c_void_p
    u32.CloseDesktop.argtypes = [ctypes.c_void_p]
    hdesk = u32.OpenInputDesktop(0, False, 0x0100)   # DESKTOP_SWITCHDESKTOP
    if not hdesk:
        return True
    u32.CloseDesktop(hdesk)
    return False


def windows_idle_seconds() -> float:
    if sys.platform != "win32":
        return 0.0

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        get_tick = ctypes.windll.kernel32.GetTickCount
        get_tick.restype = ctypes.c_uint32
        millis = calc_idle_millis_u32(get_tick(), lii.dwTime)
        return max(0.0, millis / 1000.0)
    return 0.0


class ScreenTimeTracker:
    def __init__(
        self,
        idle_threshold_sec: int = 300,
        grace_period_sec: int = 60,
        clock_drift_threshold_sec: int = 120,
        monotonic_fn: Callable[[], float] = time.monotonic,
        wall_fn: Callable[[], float] = time.time,
        idle_fn: Callable[[], float | None] = windows_idle_seconds,
        initial_used_sec: float = 0.0,
        eye_rest_sec: int = 20 * 60,
    ):
        self.idle_threshold_sec = idle_threshold_sec
        self.grace_period_sec = grace_period_sec
        self.clock_drift_threshold_sec = clock_drift_threshold_sec
        self._mono = monotonic_fn
        self._wall = wall_fn
        self._idle = idle_fn
        self._last_mono = self._mono()
        self._last_wall = self._wall()
        # Đồng hồ tin cậy: neo theo giờ máy lúc khởi động rồi chỉ tiến theo monotonic; mỗi heartbeat neo lại theo server
        self._trusted_epoch = self._last_wall
        self._trusted_mono = self._last_mono
        self.tz: dt.tzinfo | None = None   # None = múi giờ hệ thống; server gửi múi giờ gia đình qua heartbeat
        self.current_day: dt.date = self.now_local().date()
        self.used_today_sec: float = max(0.0, float(initial_used_sec))
        self.warned_marks: set[int] = set()
        self._grace_started_mono: float | None = None
        self.eye_rest_sec = eye_rest_sec   # quy tắc 20-20-20
        self._eye_sec = 0.0
        self._idle_unknown_sec = 0.0

    def now_local(self) -> dt.datetime:
        """Giờ địa phương theo đồng hồ tin cậy, không bị ảnh hưởng khi trẻ chỉnh đồng hồ hoặc múi giờ Windows."""
        epoch = self._trusted_epoch + (self._mono() - self._trusted_mono)
        return dt.datetime.fromtimestamp(epoch, tz=self.tz).replace(tzinfo=None)

    def now_utc_iso(self) -> str:
        """Giờ UTC theo đồng hồ tin cậy, cùng định dạng với LocalStore."""
        epoch = self._trusted_epoch + (self._mono() - self._trusted_mono)
        return dt.datetime.fromtimestamp(epoch, tz=dt.timezone.utc).replace(tzinfo=None).isoformat()

    def reset_today(self):
        self.used_today_sec = 0.0
        self.warned_marks.clear()
        self._grace_started_mono = None

    def eye_rest_due(self, enabled: bool) -> bool:
        """True mỗi khi em đã nhìn màn hình đủ 20 phút liền. Nghỉ quá 5 phút hoặc khóa máy thì đếm lại từ đầu."""
        if self._eye_sec < self.eye_rest_sec:
            return False
        self._eye_sec = 0.0
        return enabled

    def cancel_grace(self):
        self._grace_started_mono = None

    def tick(self, locked: bool, daily_limit_min: int, extra_min: int = 0) -> list[tuple[str, str]]:
        """Cập nhật bộ đếm, trả về danh sách sự kiện/cảnh báo phát sinh."""
        events: list[tuple[str, str]] = []
        now_m = self._mono()
        now_w = self._wall()
        dt_m = max(0.0, now_m - self._last_mono)
        dt_w = now_w - self._last_wall
        self._last_mono = now_m
        self._last_wall = now_w

        # Phát hiện chỉnh lùi hoặc tua đồng hồ hệ thống
        anomaly = abs(dt_w - dt_m) > self.clock_drift_threshold_sec
        if anomaly:
            events.append(("clock_anomaly", f"drift_{int(dt_w - dt_m)}s"))

        # Tự reset khi bước sang ngày mới theo đồng hồ tin cậy (tua đồng hồ máy không có tác dụng)
        trusted_day = self.now_local().date()
        if trusted_day > self.current_day:
            self.current_day = trusted_day
            self.reset_today()
            events.append(("day_rollover", trusted_day.isoformat()))

        # Khoảng trống dài hơn ngưỡng nghỉ nghĩa là máy vừa ngủ/ngủ đông, không phải thời gian sử dụng
        idle = self._idle()
        self._idle_unknown_sec = self._idle_unknown_sec + dt_m if idle is None else 0.0
        if locked or dt_m > self.idle_threshold_sec:
            self._eye_sec = 0.0
        elif idle is None:   # mất tín hiệu ngắn: không tính giờ nhưng cũng chưa coi là em đã nghỉ mắt
            if self._idle_unknown_sec >= self.idle_threshold_sec:
                self._eye_sec = 0.0
        elif idle < self.idle_threshold_sec:
            self.used_today_sec += dt_m
            self._eye_sec += dt_m
        else:
            self._eye_sec = 0.0

        if daily_limit_min > 0:
            total_limit_sec = max(0, (daily_limit_min + extra_min) * 60)
            rem_sec = total_limit_sec - self.used_today_sec
            for mark_min in (10, 5, 1):
                if rem_sec <= mark_min * 60 and mark_min not in self.warned_marks:
                    self.warned_marks.add(mark_min)
                    events.append(("quota_warning", f"{mark_min}m"))
                elif rem_sec > mark_min * 60:
                    self.warned_marks.discard(mark_min)   # được cộng giờ thì nhắc lại từ đầu
            if rem_sec <= 0:
                if self._grace_started_mono is None:
                    self._grace_started_mono = now_m
                    events.append(("quota_warning", "grace_60s"))
                elif not locked and (now_m - self._grace_started_mono) >= self.grace_period_sec:
                    events.append(("locked", "daily_limit"))
            else:
                self._grace_started_mono = None
        return events

    def sync_server_time(self, server_time_iso: str) -> bool:
        """Neo đồng hồ tin cậy theo giờ máy chủ. Trả về False nếu chuỗi thời gian không hợp lệ."""
        try:
            srv = dt.datetime.fromisoformat(server_time_iso.replace("Z", "+00:00"))
        except (AttributeError, ValueError):
            return False
        if srv.tzinfo is None:
            srv = srv.replace(tzinfo=dt.timezone.utc)
        self._trusted_epoch = srv.timestamp()
        self._trusted_mono = self._mono()
        return True

    def check_server_drift(self, server_time_iso: str) -> bool:
        try:
            srv = dt.datetime.fromisoformat(server_time_iso.replace("Z", "+00:00"))
            if srv.tzinfo is None:
                srv = srv.replace(tzinfo=dt.timezone.utc)
            local = dt.datetime.fromtimestamp(self._wall(), tz=dt.timezone.utc)
            return abs((local - srv).total_seconds()) > self.clock_drift_threshold_sec
        except Exception:
            return False
