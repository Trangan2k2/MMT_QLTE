"""Bộ đếm thời gian dùng máy dùng đồng hồ đơn điệu (monotonic) và phát hiện chỉnh đồng hồ hệ thống."""
import ctypes
import datetime as dt
import sys
import time
from typing import Callable


def calc_idle_millis_u32(tick_u32: int, last_dw_time_u32: int) -> int:
    """Tính thời gian nghỉ (ms) theo số học không dấu 32-bit, chống tràn mốc 24.8 & 49.7 ngày."""
    return (int(tick_u32) - int(last_dw_time_u32)) & 0xFFFFFFFF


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
        idle_fn: Callable[[], float] = windows_idle_seconds,
        initial_used_sec: float = 0.0,
    ):
        self.idle_threshold_sec = idle_threshold_sec
        self.grace_period_sec = grace_period_sec
        self.clock_drift_threshold_sec = clock_drift_threshold_sec
        self._mono = monotonic_fn
        self._wall = wall_fn
        self._idle = idle_fn
        self._last_mono = self._mono()
        self._last_wall = self._wall()
        self.current_day: dt.date = dt.datetime.fromtimestamp(self._last_wall).date()
        self.used_today_sec: float = max(0.0, float(initial_used_sec))
        self.warned_marks: set[int] = set()
        self._grace_started_mono: float | None = None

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

        # Tự reset khi bước sang ngày mới hợp lệ (không bị tua đồng hồ)
        wall_day = dt.datetime.fromtimestamp(now_w).date()
        if not anomaly and wall_day > self.current_day:
            self.current_day = wall_day
            self.used_today_sec = 0.0
            self.warned_marks.clear()
            self._grace_started_mono = None
            events.append(("day_rollover", wall_day.isoformat()))

        if not locked and self._idle() < self.idle_threshold_sec:
            self.used_today_sec += dt_m

        if daily_limit_min > 0:
            total_limit_sec = max(0, (daily_limit_min + extra_min) * 60)
            rem_sec = total_limit_sec - self.used_today_sec
            for mark_min in (10, 5, 1):
                if rem_sec <= mark_min * 60 and mark_min not in self.warned_marks:
                    self.warned_marks.add(mark_min)
                    events.append(("quota_warning", f"{mark_min}m"))
            if rem_sec <= 0:
                if self._grace_started_mono is None:
                    self._grace_started_mono = now_m
                    events.append(("quota_warning", "grace_60s"))
                elif not locked and (now_m - self._grace_started_mono) >= self.grace_period_sec:
                    events.append(("locked", "daily_limit"))
            else:
                self._grace_started_mono = None
        return events

    def check_server_drift(self, server_time_iso: str) -> bool:
        try:
            srv = dt.datetime.fromisoformat(server_time_iso.replace("Z", "+00:00"))
            if srv.tzinfo is None:
                srv = srv.replace(tzinfo=dt.timezone.utc)
            local = dt.datetime.fromtimestamp(self._wall(), tz=dt.timezone.utc)
            return abs((local - srv).total_seconds()) > self.clock_drift_threshold_sec
        except Exception:
            return False
