"""Giờ của sự kiện, chữ ký chính sách lưu trên máy, tạm nghỉ của phụ huynh, gỡ cài đặt và nhắc nghỉ mắt."""
import datetime as dt
import json
import re
import subprocess
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient

import app.main as app_main
from agent import service as agent_service
from agent import uninstall
from agent.dns_proxy import build_nxdomain, collect_blocked_domains, load_catalog
from agent.screen_time import ScreenTimeTracker
from agent.service import AgentRunner
from agent.tray_ui import format_alert_message
from app.models import Command, Device, SessionLocal

PW = "matkhau-dai-123"


def _csrf(html):
    return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)


class Family:
    """Một phụ huynh, một trẻ và một agent nói chuyện thẳng với server trong bộ nhớ."""

    def __init__(self, tmp_path, name):
        self.email = f"{name}@b.vn"
        self.web, self.dev = TestClient(app_main.app), TestClient(app_main.app)
        self.web.post("/register", data={"email": self.email, "password": PW})
        r = self.web.post("/children", data={"csrf": _csrf(self.web.get("/dashboard").text), "name": "Bé Tí", "age": 9})
        self.cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1))
        html = self.post("enroll").text
        code = re.search(r'class="code">([A-Z0-9]{8})', html).group(1)
        self.data_dir = tmp_path
        self.r = self.boot()
        self.did = self.r.net.enroll(code, fingerprint="f")["device_id"]
        assert self.r.sync_policy_now()

    def boot(self):
        r = AgentRunner(server_url="http://testserver", data_dir=self.data_dir, dns_port=0, ipc_port=0)
        r.net.client = self.dev
        return r

    def post(self, path, **data):
        html = self.web.get(f"/children/{self.cid}").text
        return self.web.post(f"/children/{self.cid}/{path}", data={"csrf": _csrf(html), **data})

    def page(self, tab):
        return self.web.get(f"/children/{self.cid}?tab={tab}").text

    def beat(self):
        hb = self.r.net.heartbeat(self.r.policy["version"], 0, "ALLOWED", [])
        for cmd in hb["commands"]:
            self.r._apply_command(cmd)
        return hb


@pytest.fixture
def fam(tmp_path, request):
    f = Family(tmp_path, "pu-" + request.node.name.replace("_", "-").lower()[:50])
    yield f
    f.r.stop()


# ---------- Giờ của sự kiện ----------
def test_event_time_follows_trusted_clock_and_parent_sees_anomaly(fam):
    """Lùi đồng hồ Windows 30 ngày: sự kiện vẫn mang giờ thật nên phụ huynh thấy cảnh báo."""
    r = fam.r
    real_wall = r.tracker._wall
    r.tracker._wall = lambda: real_wall() - 30 * 86400
    for etype, subj in r.tracker.tick(False, 120):
        r.store.enqueue_event("ev_" + etype, etype, subject=subj)
    ev = next(e for e in r.store.peek_events() if e["type"] == "clock_anomaly")
    ts = dt.datetime.fromisoformat(ev["ts"].replace("Z", "+00:00"))
    assert abs((ts - dt.datetime.now(dt.timezone.utc)).total_seconds()) < 10
    r.net.flush_events()
    assert fam.web.get(f"/children/{fam.cid}/live").json()["anomalies"] == 1


def test_event_time_is_independent_of_system_clock(tmp_path, monkeypatch):
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    monkeypatch.setattr("agent.local_store._now_iso", lambda: "2020-01-01T00:00:00")   # đồng hồ Windows bị lùi
    r.store.enqueue_event("ev_1", "locked")
    assert not r.store.peek_events()[0]["ts"].startswith("2020")
    r.stop()


# ---------- Chữ ký chính sách lưu trên máy ----------
def _tamper(store, **changes):
    body = store.load_policy()[0]
    store.conn.execute("UPDATE policy_cache SET body = ?", (json.dumps({**body, **changes}),))
    store.conn.commit()


def test_cached_policy_is_verified_before_use(fam):
    net = fam.r.net
    assert net.get_effective_policy()[1] == "ok"
    _tamper(fam.r.store, weekday_limit_min=9999)
    assert net.get_effective_policy() == (None, "bad_signature")


def test_offline_boot_rejects_tampered_policy(fam, monkeypatch):
    _tamper(fam.r.store, weekday_limit_min=9999, weekend_limit_min=9999, daily_limit_min=9999)
    fam.r.stop()
    fam.r = r = fam.boot()
    monkeypatch.setattr(r, "sync_policy_now", lambda: False)   # khởi động khi mất mạng
    monkeypatch.setattr(r.net, "heartbeat", lambda *a: None)
    t = threading.Thread(target=r.run_forever, daemon=True)
    t.start()
    time.sleep(1.0)
    r.stop_event.set()
    t.join(timeout=5)
    assert r._base_daily_limit_min() == agent_service.DEFAULT_POLICY["daily_limit_min"]
    assert "policy_rejected" in [a["kind"] for a in r.get_recent_alerts()]


# ---------- Tạm nghỉ của phụ huynh ----------
def test_pause_stops_all_controls_then_resumes(fam, monkeypatch):
    r = fam.r
    # Trưa thứ Tư theo giờ gia đình, ngoài mọi giới hạn lịch
    base, start = r.tracker._mono, dt.datetime(2026, 12, 23, 5, 0, tzinfo=dt.timezone.utc)
    skew = [0.0]
    r.tracker._mono = lambda: base() + skew[0]
    r._sync_clock(start.isoformat(), 7)
    r._apply_command({"type": "lock", "cmd_id": 900001})
    fam.post("command", type="pause")
    fam.beat()
    assert r.locked is False and 7100 < r.pause_left_sec() <= 7200

    forwarded = []
    monkeypatch.setattr(r.dns, "_forward_upstream", lambda p: forwarded.append(p) or p)
    q = b"\x00\x01\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x08facebook\x03com\x00\x00\x01\x00\x01"
    doh = b"\x00\x02\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x03dns\x06google\x00\x00\x01\x00\x01"
    queued = len(r.store.peek_events())
    assert r.dns.handle_packet(q) == q and len(r.store.peek_events()) == queued   # mở và không ghi nhận
    assert r.dns.handle_packet(doh) == build_nxdomain(doh, len(doh))
    assert collect_blocked_domains(r.policy, load_catalog(), r._dns_runtime_state()) == set()

    r.tracker.used_today_sec = 99999.0
    r.tracker._idle = lambda: 0.0
    assert r._paused_tick() is True and r.locked is False
    assert r.tracker.used_today_sec == 99999.0
    r._apply_command({"type": "sub_time", "minutes": 5, "cmd_id": 900002})
    assert r._paused_tick() is True and r.locked is False

    skew[0] += 7201
    assert r._paused_tick() is False
    assert r.dns.handle_packet(q) == build_nxdomain(q, len(q))
    assert [a["kind"] for a in r.get_recent_alerts()][-2:] == ["resumed", "blocked_domain"]


def test_pause_is_audited_visible_and_can_end_early(fam):
    fam.post("command", type="pause", minutes="999")
    fam.beat()
    assert "Đang tạm nghỉ" in fam.page("remote") and "Kết thúc tạm nghỉ" in fam.page("remote")
    audit = fam.r.net.get_my_audit()
    assert audit[0]["action"] == "command_pause" and audit[0]["label"].startswith("Tạm nghỉ")
    fam.post("command", type="resume")
    fam.beat()
    assert fam.r.pause_left_sec() == 0 and "Đang tạm nghỉ" not in fam.page("remote")


def test_lock_ends_pause(fam):
    fam.post("command", type="pause")
    fam.post("command", type="lock")
    fam.beat()
    assert fam.r.locked is True and fam.r.pause_left_sec() == 0
    assert "Đang tạm nghỉ" not in fam.page("remote")


@pytest.mark.parametrize("age_min,left", [(90, 30), (121, 0)])
def test_late_device_only_gets_the_rest_of_the_pause(fam, age_min, left):
    fam.post("command", type="pause")
    with SessionLocal() as db:
        db.query(Command).filter_by(device_id=fam.did).one().created_at -= dt.timedelta(minutes=age_min)
        db.commit()
    cmds = fam.beat()["commands"]
    assert [c["minutes"] for c in cmds] == ([left] if left else [])
    assert -(-fam.r.pause_left_sec() // 60) == left


def test_pause_survives_restart_but_not_a_clock_set_back(fam):
    fam.r._apply_command({"type": "pause", "minutes": 120, "cmd_id": 900003})
    fam.r.stop()
    fam.r = fam.boot()
    assert fam.r.pause_left_sec() > 7000
    fam.r._sync_clock((dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5)).isoformat())
    assert fam.r.pause_left_sec() == 0


# ---------- Gỡ cài đặt bằng mật khẩu phụ huynh ----------
def test_uninstall_requires_owner_password_and_is_logged(fam, tmp_path_factory):
    other = Family(tmp_path_factory.mktemp("other"), "pu-nguoi-khac")
    net, store = fam.r.net, fam.r.store
    assert net.authorize_uninstall(other.email, PW)[0] == ""      # phụ huynh khác, mật khẩu đúng của chính họ
    assert net.authorize_uninstall(fam.email, "sai-mat-khau")[0] == ""
    other.r.stop()

    ok, ticket = uninstall.authorize(net, store, lambda: fam.email, lambda: PW)
    assert ok and ticket
    assert uninstall.finish(net, store, ticket) is True
    assert store.get_kv("device_id") == "" and store.load_policy()[0] is None
    with SessionLocal() as db:
        assert db.get(Device, fam.did).revoked is True
    assert "Agent đã được gỡ cài đặt" in fam.page("overview")
    log = fam.page("profile")
    assert "Đã gỡ cài đặt khỏi máy" in log and "sai mật khẩu" in log
    assert net.finish_uninstall(ticket) is False   # phiếu chỉ dùng một lần


def test_uninstall_shares_login_lockout(fam):
    for _ in range(5):
        assert fam.r.net.authorize_uninstall(fam.email, "sai-mat-khau")[1].startswith("Sai email")
    assert "nhiều lần" in fam.r.net.authorize_uninstall(fam.email, PW)[1]
    assert fam.web.post("/login", data={"email": fam.email, "password": PW}).status_code == 429


def test_uninstall_stops_when_server_is_unreachable(tmp_path):
    r = AgentRunner(server_url="http://127.0.0.1:1", data_dir=tmp_path, dns_port=0, ipc_port=0)
    r.store.set_kv("device_id", "1")
    assert uninstall.authorize(r.net, r.store, lambda: "a@b.vn", lambda: PW) == (False, "")
    r.stop()


def test_uninstall_allowed_without_password_after_revoke(fam):
    fam.post(f"devices/{fam.did}/revoke")
    assert uninstall.authorize(fam.r.net, fam.r.store, None, None) == (True, "")


def test_uninstall_script_asks_before_removing():
    ps1 = (uninstall.Path(__file__).resolve().parent.parent / "scripts" / "ogk_service.ps1").read_text(encoding="utf-8-sig")
    body = ps1[ps1.index("function Uninstall-OgkService"):ps1.index("function Show-OgkServiceStatus")]
    assert body.index("Confirm-ParentPassword") < body.index("Stop-Service") < body.index("win_service.py remove")
    assert body.index("-DnsAction 'restore'") < body.index("Complete-Uninstall")


# ---------- Nhắc nghỉ mắt 20-20-20 ----------
def test_eye_rest_every_20_minutes_of_continuous_use():
    mono, idle = [0.0], [0.0]
    tr = ScreenTimeTracker(monotonic_fn=lambda: mono[0], wall_fn=lambda: mono[0], idle_fn=lambda: idle[0])

    def run(seconds, locked=False):
        due = 0
        for _ in range(seconds // 2):
            mono[0] += 2
            tr.tick(locked, 0)
            due += tr.eye_rest_due(True)
        return due

    assert run(1198) == 0 and run(2) == 1
    assert run(1200) == 1
    assert run(1000) == 0
    idle[0] = 301.0          # rời máy đủ lâu thì mắt đã được nghỉ
    run(2)
    idle[0] = 0.0
    assert run(1000) == 0
    run(2, locked=True)
    assert run(1000) == 0


def test_eye_rest_is_policy_controlled_and_never_sent_to_server(fam):
    assert fam.r.policy["eye_rest"] is True              # bé 9 tuổi: bật sẵn
    assert app_main.default_policy(14)["eye_rest"] is False
    fam.post("eye-rest")
    assert fam.r.sync_policy_now() and fam.r.policy["eye_rest"] is False
    fam.post("eye-rest", enabled="1")
    assert fam.r.sync_policy_now() and fam.r.policy["eye_rest"] is True
    fam.r.record_alert("eye_rest")
    assert "6 mét" in format_alert_message(fam.r.get_recent_alerts()[-1])
    assert "eye_rest" not in [e["type"] for e in fam.r.store.peek_events()]


def test_eye_rest_survives_short_signal_loss():
    mono, idle = [0.0], [0.0]
    tr = ScreenTimeTracker(monotonic_fn=lambda: mono[0], wall_fn=lambda: mono[0], idle_fn=lambda: idle[0])

    def run(seconds):
        due = 0
        for _ in range(seconds // 2):
            mono[0] += 2
            tr.tick(False, 0)
            due += tr.eye_rest_due(True)
        return due

    assert run(1000) == 0
    idle[0] = None           # mất tín hiệu 20 giây: không tính giờ, không đếm lại
    assert run(20) == 0 and tr.used_today_sec == 1000
    idle[0] = 0.0
    assert run(200) == 1
    run(1000)
    idle[0] = None           # mất tín hiệu quá ngưỡng nghỉ thì đếm lại
    run(300)
    idle[0] = 0.0
    assert run(1000) == 0


def _silent_tray_runner(tmp_path, monkeypatch):
    """Giao diện là tiến trình thật nhưng không gửi tín hiệu nào; đồng hồ do test điều khiển."""
    clock, trays = [1000.0], []
    monkeypatch.setattr(agent_service.time, "monotonic", lambda: clock[0])

    def launch(_dir):
        trays.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]))
        return trays[-1].pid

    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0, require_tray=True, launch_tray_fn=launch)
    r.net.flush_events = lambda: 0
    return r, clock, trays


def test_silent_tray_is_replaced_not_duplicated(tmp_path, monkeypatch):
    r, clock, trays = _silent_tray_runner(tmp_path, monkeypatch)
    try:
        r._check_tray()
        r._tray_mono, r._tray_idle_sec = clock[0], 3.0
        for _ in range(12):                      # im lặng 24 giây: vẫn một giao diện, vẫn tính giờ
            clock[0] += 2
            r._check_tray()
        assert len(trays) == 1 and r._idle_seconds() == 27.0
        for _ in range(10):                      # treo hẳn: đóng bản cũ rồi mới mở bản mới
            clock[0] += 2
            r._check_tray()
        assert len(trays) == 2 and trays[0].wait(timeout=10) != 0 and trays[1].poll() is None
        assert r._idle_seconds() is None
        r._tray_mono = clock[0]
        r._check_tray()
        assert r._tray_missing_since is None
    finally:
        r.stop()
        for t in trays:
            t.kill(); t.wait()


def test_killed_tray_is_reopened_quickly(tmp_path, monkeypatch):
    r, clock, trays = _silent_tray_runner(tmp_path, monkeypatch)
    try:
        r._check_tray()
        r._tray_mono = clock[0]
        trays[0].kill(); trays[0].wait()
        clock[0] += 16
        r._check_tray()
        assert len(trays) == 2
    finally:
        r.stop()
        for t in trays:
            t.kill(); t.wait()


def test_tray_that_never_reports_still_stops_agent(tmp_path, monkeypatch):
    r, clock, trays = _silent_tray_runner(tmp_path, monkeypatch)
    try:
        for _ in range(80):
            r._check_tray(); clock[0] += 2
            if r.stop_event.is_set(): break
        assert r.stop_event.is_set() and clock[0] - 1000.0 <= 140
        assert [e["subject"] for e in r.store.peek_events()] == ["no_tray_icon"]
    finally:
        r.stop()
        for t in trays:
            t.kill(); t.wait()
