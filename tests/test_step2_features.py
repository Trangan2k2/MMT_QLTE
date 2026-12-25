"""Kiểm thử Bước 2: hạn mức ngày thường/cuối tuần, sub_time, khóa lịch 7×48, khóa xuyên Virtual Desktop, NT4 & F3."""
import datetime as dt
import re
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from agent.app_controller import AppController
from agent.screen_time import ScreenTimeTracker
from agent.service import AgentRunner
from agent.tray_ui import (
    explain_block_reason,
    format_alert_message,
    format_lock_screen_copy,
    format_requests_text,
)
from agent.win_lock import (
    GWL_EXSTYLE,
    GWLP_HWNDPARENT,
    LLKHF_ALTDOWN,
    SM_CXVIRTUALSCREEN,
    SM_CYVIRTUALSCREEN,
    SM_XVIRTUALSCREEN,
    SM_YVIRTUALSCREEN,
    VK_ESCAPE,
    VK_F4,
    VK_LWIN,
    VK_RWIN,
    VK_TAB,
    WS_EX_APPWINDOW,
    WS_EX_TOOLWINDOW,
    WS_EX_TOPMOST,
    get_virtual_screen_rect,
    pin_window_all_virtual_desktops,
    should_block_key_event,
)
from app.main import app, policy_daily_limit_min


def _csrf(html: str) -> str:
    return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)


def _setup_parent_and_child(c: TestClient, email: str):
    c.post("/register", data={"email": email, "password": "matkhau-dai-123"}, follow_redirects=False)
    t = _csrf(c.get("/dashboard").text)
    r = c.post("/children", data={"csrf": t, "name": "Bé Nam", "age": 10}, follow_redirects=True)
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1))
    t = _csrf(r.text)
    code = re.search(
        r'class="code">([A-Z0-9]{8})',
        c.post(f"/children/{cid}/enroll", data={"csrf": t}, follow_redirects=True).text,
    ).group(1)
    dev = c.post("/api/device/enroll", json={"code": code, "fingerprint": "fp-step2", "name": "Win-Nam"}).json()
    return cid, t, dev


def test_weekday_weekend_limits_and_legacy_daily_compat(tmp_path):
    c = TestClient(app)
    cid, t, dev = _setup_parent_and_child(c, "wdwe@b.vn")
    hdr = {"Authorization": "Bearer " + dev["token"]}

    c.post(f"/children/{cid}/limit", data={"csrf": t, "weekday": 90, "weekend": 150})
    pol = c.get("/api/device/policy", headers=hdr).json()["policy"]
    assert pol["weekday_limit_min"] == 90 and pol["weekend_limit_min"] == 150

    mon = dt.date(2026, 12, 21)
    sat = dt.date(2026, 12, 26)
    assert policy_daily_limit_min(pol, mon) == 90
    assert policy_daily_limit_min(pol, sat) == 150

    runner = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    try:
        runner.policy = pol
        assert runner._base_daily_limit_min(dt.datetime(2026, 12, 21, 10, 0)) == 90
        assert runner._base_daily_limit_min(dt.datetime(2026, 12, 26, 10, 0)) == 150
    finally:
        runner.stop()

    # Tương thích ngược với tham số legacy `daily`
    c.post(f"/children/{cid}/limit", data={"csrf": t, "daily": 80})
    pol2 = c.get("/api/device/policy", headers=hdr).json()["policy"]
    assert pol2["daily_limit_min"] == 80 and pol2["weekday_limit_min"] == 80 and pol2["weekend_limit_min"] == 80


def test_sub_time_command_reduces_quota_and_locks_at_zero_without_unlimited_bug(tmp_path):
    c = TestClient(app)
    cid, t, dev = _setup_parent_and_child(c, "subtime@b.vn")
    hdr = {"Authorization": "Bearer " + dev["token"]}

    # Dùng cả luồng phụ huynh + /kid kiểm tra hiển thị giảm giờ
    c.post(f"/children/{cid}/command", data={"csrf": t, "type": "sub_time", "minutes": 30})
    hb = c.post("/api/device/heartbeat", headers=hdr, json={"policy_version": 1}).json()
    assert hb["commands"][0]["type"] == "sub_time" and hb["commands"][0]["minutes"] == 30
    rep = c.get("/api/device/me/report", headers=hdr).json()
    assert rep["extra_today_min"] == -30

    ov_html = c.get(f"/children/{cid}?tab=overview").text
    assert "-30p hôm nay" in ov_html

    # Test AgentRunner giảm giờ xuống đúng 0 -> khóa ngay và không coi 0 là không giới hạn
    runner = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    try:
        runner.policy = {
            "daily_limit_min": 60,
            "weekday_limit_min": 60,
            "weekend_limit_min": 60,
            "web": {},
            "apps": [],
            "safesearch": True,
            "exempt": [],
        }
        runner.tracker.used_today_sec = 20 * 60.0
        runner._apply_command({"cmd_id": 10, "type": "sub_time", "minutes": 60})
        assert runner.extra_min == -60
        assert runner._effective_daily_limit_min() == 0
        assert runner.locked is True and runner._locked_by_quota is True
        assert any(a["kind"] == "time_reduced" and "30m" not in a["subject"] for a in runner.get_recent_alerts(10))
        assert "giảm 60m" in format_alert_message({"kind": "time_reduced", "subject": "60m"})

        # ScreenTimeTracker khi daily_limit_min=60 và extra_min=-60 phải phát cảnh báo/khóa, không bỏ qua
        mono = [0.0]
        wall = [0.0]
        tr = ScreenTimeTracker(grace_period_sec=60, monotonic_fn=lambda: mono[0], wall_fn=lambda: wall[0], idle_fn=lambda: 0.0)
        evs1 = tr.tick(locked=False, daily_limit_min=60, extra_min=-60)
        assert ("quota_warning", "grace_60s") in evs1
        mono[0] += 60.0
        wall[0] += 60.0
        evs2 = tr.tick(locked=False, daily_limit_min=60, extra_min=-60)
        assert ("locked", "daily_limit") in evs2
    finally:
        runner.stop()


def test_schedule_matrix_7x48_locks_machine_within_cycle_and_parent_override(tmp_path):
    runner = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    try:
        blocked_row = "0" * 48
        allow_row = "1" * 48
        runner.policy = {
            "version": 1,
            "daily_limit_min": 120,
            "weekday_limit_min": 120,
            "weekend_limit_min": 120,
            "schedule_matrix": [blocked_row] * 7,
            "web": {},
            "apps": [],
        }
        now_t = dt.datetime.now()
        assert runner.enforce_schedule_lock(now_t) is True
        assert runner.locked is True and runner._locked_by_schedule is True
        title, _desc = format_lock_screen_copy("schedule", 10, 120)
        assert "NGOÀI KHUNG GIỜ" in title

        # Phụ huynh bấm Mở khóa -> override tạm thời cho slot 30 phút hiện tại
        runner._apply_command({"cmd_id": 201, "type": "unlock"})
        assert runner.locked is False
        assert runner.enforce_schedule_lock(now_t) is False

        # Đổi sang lịch cho phép -> tự mở khóa khi hết slot khóa
        runner._schedule_override_slot = None
        assert runner.enforce_schedule_lock(now_t) is True
        runner.policy = {**runner.policy, "schedule_matrix": [allow_row] * 7}
        assert runner.enforce_schedule_lock(now_t) is False
        assert runner.locked is False and runner._locked_by_schedule is False
    finally:
        runner.stop()


def test_win_lock_shortcut_blocker_virtual_screen_and_pinning():
    # Chặn các phím chuyển desktop / cửa sổ, nhưng vẫn cho gõ chữ/số bình thường
    assert should_block_key_event(VK_LWIN, 0, ctrl_down=False) is True
    assert should_block_key_event(VK_RWIN, 0, ctrl_down=False) is True
    assert should_block_key_event(VK_TAB, LLKHF_ALTDOWN, ctrl_down=False) is True
    assert should_block_key_event(VK_ESCAPE, LLKHF_ALTDOWN, ctrl_down=False) is True
    assert should_block_key_event(VK_F4, LLKHF_ALTDOWN, ctrl_down=False) is True
    assert should_block_key_event(VK_ESCAPE, 0, ctrl_down=True) is True
    assert should_block_key_event(ord("A"), 0, ctrl_down=False) is False
    assert should_block_key_event(ord("5"), 0, ctrl_down=False) is False
    assert should_block_key_event(0x0D, 0, ctrl_down=False) is False  # Enter

    metrics = {
        SM_XVIRTUALSCREEN: -1920,
        SM_YVIRTUALSCREEN: 0,
        SM_CXVIRTUALSCREEN: 3840,
        SM_CYVIRTUALSCREEN: 1080,
    }
    assert get_virtual_screen_rect(platform="win32", metrics_fn=lambda k: metrics[k]) == (-1920, 0, 3840, 1080)
    assert get_virtual_screen_rect(platform="linux") is None

    mock_u32 = MagicMock()
    mock_u32.GetWindowLongPtrW.return_value = WS_EX_APPWINDOW
    assert pin_window_all_virtual_desktops(12345, platform="win32", user32=mock_u32) is True
    mock_u32.SetWindowLongPtrW.assert_any_call(12345, GWLP_HWNDPARENT, 0)
    expected_ex = (WS_EX_APPWINDOW | WS_EX_TOOLWINDOW | WS_EX_TOPMOST) & ~WS_EX_APPWINDOW
    mock_u32.SetWindowLongPtrW.assert_any_call(12345, GWL_EXSTYLE, expected_ex)
    mock_u32.SetWindowPos.assert_called_once()


def test_f3_events_app_start_unlock_request_override_granted_and_nt4_explain():
    mono = [100.0]
    ctrl = AppController(monotonic_fn=lambda: mono[0])
    pol = {
        "daily_limit_min": 120,
        "apps": [{"name": "Toán", "exe": "math.exe", "sha256": "", "group": "study", "enabled": True}],
        "groups": {"study": {"days": "1111111", "start": "00:00", "end": "23:59", "limit_min": 0}},
    }
    starts: list[str] = []
    stops: list[tuple[str, int]] = []
    now_ok = dt.datetime(2026, 12, 25, 10, 0)

    # Emit on_start đúng 1 lần khi app bắt đầu chạy
    ctrl.enforce_once(pol, False, 0, now_local=now_ok, on_start=starts.append, on_stop=lambda e, d: stops.append((e, d)),
                      processes=[{"pid": 1, "name": "math.exe", "exe": ""}])
    mono[0] += 10.0
    ctrl.enforce_once(pol, False, 0, now_local=now_ok, on_start=starts.append, on_stop=lambda e, d: stops.append((e, d)),
                      processes=[{"pid": 1, "name": "math.exe", "exe": ""}])
    mono[0] += 5.0
    ctrl.enforce_once(pol, False, 0, now_local=now_ok, on_start=starts.append, on_stop=lambda e, d: stops.append((e, d)),
                      processes=[])
    assert starts == ["math.exe"]
    assert stops == [("math.exe", 15)]

    # Kiểm tra NT4 explanation & F3 events trên Server
    msg = explain_block_reason("blocked_app", "schedule_closed", owner_note="Mẹ An")
    assert "ngoài khung giờ" in msg.lower() and "Mẹ An" in msg

    c = TestClient(app)
    cid, t, dev = _setup_parent_and_child(c, "f3ev@b.vn")
    hdr = {"Authorization": "Bearer " + dev["token"]}
    req_res = c.post("/api/device/requests", headers=hdr,
                     json={"kind": "unblock_domain", "subject": "olm.vn", "reason": "Học bài"}).json()
    c.post(f"/requests/{req_res['request_id']}/answer", data={"csrf": t, "decision": "approve"})

    my_reqs = c.get("/api/device/me/requests", headers=hdr).json()
    assert len(my_reqs) == 1 and my_reqs[0]["status"] == "approved"
    assert "[ĐÃ DUYỆT]" in format_requests_text(my_reqs)

    from app.models import Ev, SessionLocal
    from sqlalchemy import select
    with SessionLocal() as db:
        ev_types = {e.type for e in db.scalars(select(Ev).where(Ev.child_id == cid))}
    assert "unlock_request" in ev_types
    assert "override_granted" in ev_types
