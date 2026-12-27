"""Kiểm thử 5 lỗi tìm thấy khi rà soát: thư mục dữ liệu, IPC, bộ đếm giờ, hạn ngoại tuyến, ghim CA."""
import base64
import datetime as dt
import io
import os
import subprocess
import sys
import types
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import agent.net_client as net_client
import agent.service as service
import agent.start as start
from agent.local_store import LocalStore
from agent.net_client import CA_PIN_HOST_KEY, CA_PIN_NAME, AgentNetClient
from agent.service import AgentRunner

ROOT = Path(__file__).resolve().parent.parent
LAN, REMOTE = "https://192.168.1.10:8443", "https://may-chu.example.ts.net"


# ---------- 1. Lần chạy thứ hai không được đòi ghép đôi lại ----------
@pytest.fixture
def windows_user(tmp_path, monkeypatch):
    """Cửa sổ Windows thường (chưa nâng quyền), thư mục ProgramData đã bị khóa ACL."""
    prog = tmp_path / "ProgramData"
    prog.mkdir()
    (tmp_path / "cwd").mkdir()
    monkeypatch.chdir(tmp_path / "cwd")
    monkeypatch.delenv("OGK_AGENT_DIR", raising=False)
    monkeypatch.setattr(start, "DEFAULT_DATA_DIR", prog)
    monkeypatch.setattr(start, "_is_writable_dir", lambda p: Path(p) != prog)
    monkeypatch.setattr(start, "_is_admin", lambda: False)
    monkeypatch.setattr(start, "sys", types.SimpleNamespace(
        platform="win32", argv=["start"], stderr=io.StringIO(), stdin=sys.stdin, executable=sys.executable, exit=sys.exit))
    return prog


def test_locked_data_dir_is_kept_on_second_run(windows_user):
    assert start.resolve_data_dir() == Path.cwd() / "agent_data"   # chưa từng ghép đôi
    (windows_user / "agent.db").touch()
    assert start.resolve_data_dir() == windows_user


def test_without_admin_rights_asks_for_them_instead_of_pairing(windows_user, monkeypatch):
    (windows_user / "agent.db").touch()
    monkeypatch.setattr(start, "_has_gui_display", lambda: False)
    monkeypatch.setattr(start, "prompt_enroll_cli", lambda *_a: pytest.fail("không được đòi ghép đôi lại"))
    monkeypatch.setattr(sys, "argv", ["start", "--no-elevate"])
    with pytest.raises(SystemExit) as e:
        start.main()
    assert e.value.code == 1 and "Administrator" in start.sys.stderr.getvalue()
    assert not (Path.cwd() / "agent_data").exists()


# ---------- 2. Trẻ đọc được ipc.token nhưng không điều khiển được agent ----------
def _ipc(r, path, body=None, **headers):
    tok = (r.data_dir / "ipc.token").read_text()
    return httpx.post(f"http://127.0.0.1:{r.bound_ipc_port}{path}", json=body or {},
                      headers={"X-IPC-Token": tok, **headers}, trust_env=False)


def test_child_ipc_token_cannot_shut_down_agent(tmp_path):
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    r._start_ipc()
    try:
        assert _ipc(r, "/shutdown").status_code == 403
        assert _ipc(r, "/shutdown", **{"X-Admin-Token": r.ipc_token}).status_code == 403
        assert not r.stop_event.is_set()
        assert r.admin_token not in (tmp_path / "ipc.token").read_text()
        assert start.shutdown_ipc_runner(r.bound_ipc_port, tmp_path) is True   # quản trị viên đọc được agent.db
        assert r.stop_event.is_set()
    finally:
        r.stop()   # gọi lần hai không được lỗi


FAKE_TRAY = """
import sys, httpx
r = httpx.post(sys.argv[1], json={"icon_visible": True, "idle_sec": 99999}, headers={"X-IPC-Token": sys.argv[2]}, trust_env=False)
print(r.status_code)
"""


def _post_from_other_process(r):
    out = subprocess.run([sys.executable, "-c", FAKE_TRAY, f"http://127.0.0.1:{r.bound_ipc_port}/tray", r.ipc_token],
                         capture_output=True, text=True, timeout=20)
    assert out.stdout.strip() == "204", out.stderr


def test_service_ignores_presence_from_foreign_process(tmp_path):
    tray = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])   # giao diện thật, không phải nguồn giả mạo
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0, require_tray=True, launch_tray_fn=lambda _d: tray.pid)
    r._start_ipc()
    try:
        r._check_tray()
        _post_from_other_process(r)
        assert not r._tray_alive()
    finally:
        r.stop()
        tray.kill()
        tray.wait()


def test_service_accepts_child_process_of_tray_and_remembers_it_after_restart(tmp_path):
    """python.exe của .venv trên Windows mở thêm tiến trình con: báo cáo đến từ tiến trình con đó."""
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0, require_tray=True, launch_tray_fn=lambda _d: os.getpid())
    r._check_tray()
    r.stop()
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0, require_tray=True, launch_tray_fn=lambda _d: "error")
    r._start_ipc()
    try:
        _post_from_other_process(r)
        assert r._tray_alive() and r._idle_seconds() == 99999
    finally:
        r.stop()


def test_console_agent_measures_idle_itself(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "windows_idle_seconds", lambda: 3.0)
    monkeypatch.setattr(service, "windows_session_locked", lambda: False)
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    r._start_ipc()
    try:
        _ipc(r, "/tray", {"icon_visible": True, "idle_sec": 99999})
        assert r._idle_seconds() == 3.0
    finally:
        r.stop()


# ---------- 3. Đổi ngày nhiều lần khi ngắt mạng ----------
TODAY = dt.date.today()


def _boot(tmp_path, monkeypatch, shift):
    """Khởi động agent khi đồng hồ Windows lệch `shift` ngày."""
    monkeypatch.setattr(service, "local_today", lambda _tz: TODAY + dt.timedelta(days=shift))
    return AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)


def _noon_utc(day):
    return dt.datetime.combine(day, dt.time(12)).astimezone(dt.timezone.utc).isoformat()


def _save(tmp_path, day, used, **kw):
    st = LocalStore(tmp_path / "agent.db")
    st.save_daily_state(day.isoformat(), used_sec=used, **kw)
    st.close()


def test_moving_date_forward_and_back_offline_keeps_counter(tmp_path, monkeypatch):
    _save(tmp_path, TODAY, 7000, extra_min=5, group_sec={"game": 600.0})
    _boot(tmp_path, monkeypatch, 1).stop()
    r = _boot(tmp_path, monkeypatch, 0)
    assert r.tracker.used_today_sec == 7000 and r.extra_min == 5   # chưa cần có mạng
    r._sync_clock(_noon_utc(TODAY))
    r._sync_clock(_noon_utc(TODAY))
    assert r.tracker.used_today_sec == 7000 and r.apps.group_used_sec["game"] == 600.0
    r.stop()


@pytest.mark.parametrize("shifts", [(1, 2), (-1, -2), (1, 2, 0)])
def test_time_used_under_fake_dates_counts_towards_today(tmp_path, monkeypatch, shifts):
    r = _boot(tmp_path, monkeypatch, 0)
    r._sync_clock(_noon_utc(TODAY))
    r.tracker.used_today_sec = 7000
    r.stop()
    for s in shifts:
        r = _boot(tmp_path, monkeypatch, s)
        r.tracker.used_today_sec += 100
        if s != shifts[-1]:
            r.stop()
    r._sync_clock(_noon_utc(TODAY))
    assert r.tracker.current_day == TODAY
    assert r.tracker.used_today_sec == 7000 + 100 * len(shifts)
    r.stop()


def test_real_earlier_days_offline_are_not_added(tmp_path, monkeypatch):
    r = _boot(tmp_path, monkeypatch, -3)
    r._sync_clock(_noon_utc(TODAY - dt.timedelta(days=3)))
    r.tracker.used_today_sec = 5000
    r.stop()
    for s in (-2, -1, 0):   # ba ngày thật liên tiếp không có mạng
        r = _boot(tmp_path, monkeypatch, s)
        assert r.tracker.used_today_sec == 0
        r.tracker.used_today_sec = 300
        if s:
            r.stop()
    r._sync_clock(_noon_utc(TODAY))
    assert r.tracker.used_today_sec == 300
    r.stop()


def test_counter_saved_by_previous_version_is_restored(tmp_path, monkeypatch):
    _save(tmp_path, TODAY, 7000)
    st = LocalStore(tmp_path / "agent.db")
    st.set_kv("prev_daily_state", st.get_kv("daily_state"))   # định dạng cũ: đúng một trạng thái
    st.set_kv("daily_state", "")
    st.close()
    r = _boot(tmp_path, monkeypatch, 1)
    r._sync_clock(_noon_utc(TODAY))
    assert r.tracker.used_today_sec == 7000
    r.stop()


# ---------- 4. Hạn chính sách ngoại tuyến ----------
def _save_signed(r, body):
    key = Ed25519PrivateKey.generate()
    r.store.set_kv("pubkey", base64.b64encode(key.public_key().public_bytes_raw()).decode())
    r.store.save_policy(body["version"], body, base64.b64encode(key.sign(net_client.canonical_json(body))).decode())


def test_moving_windows_clock_offline_does_not_drop_policy(tmp_path, monkeypatch):
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    _save_signed(r, {"version": 5, "daily_limit_min": 30, "web": {}})
    r.policy = {"version": 5, "daily_limit_min": 30, "web": {}}

    class ForwardClock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime.now(tz) + dt.timedelta(days=30)

    monkeypatch.setattr(net_client, "dt", types.SimpleNamespace(datetime=ForwardClock, timezone=dt.timezone, timedelta=dt.timedelta))
    r._apply_offline_policy()
    assert r.policy["daily_limit_min"] == 30
    r.tracker._mono = lambda base=r.tracker._mono: base() + 8 * 86400   # thật sự mất kết nối 8 ngày
    r._apply_offline_policy()
    assert r.policy["daily_limit_min"] == service.DEFAULT_POLICY["daily_limit_min"]
    r.stop()


def test_policy_age_uses_server_time_when_windows_clock_is_wrong(tmp_path):
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    server_now = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=40)   # máy của trẻ chậm 40 ngày
    r._sync_clock(server_now.isoformat())
    _save_signed(r, {"version": 5})
    cached = dt.datetime.fromisoformat(r.store.load_policy()[2]).replace(tzinfo=dt.timezone.utc)
    assert abs((cached - server_now).total_seconds()) < 5
    assert r.net.get_effective_policy()[1] == "ok"
    r.stop()


# ---------- 5. Ghim CA theo đúng máy chủ ----------
@pytest.fixture(scope="module")
def ca_pem(tmp_path_factory):
    d = tmp_path_factory.mktemp("ca")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_lab_cert.py"), "192.168.1.10"], cwd=d, check=True)
    return d / "certs" / "ca.pem"


def _client(data_dir, url):
    return AgentNetClient(url, LocalStore(data_dir / "agent.db"))


def test_pinned_ca_applies_only_to_its_server(tmp_path, ca_pem):
    start.pin_server_ca(tmp_path, str(ca_pem), LAN)
    assert _client(tmp_path, REMOTE).verify_tls is True   # kho CA công khai, vẫn kiểm tra chứng chỉ
    assert len(_client(tmp_path, LAN).verify_tls.get_ca_certs()) == 1   # quay lại LAN thì vẫn chỉ tin CA đã ghim


@pytest.mark.parametrize("how", ["old_version", "no_server_arg"])
def test_pin_without_host_belongs_to_enrolled_server(tmp_path, ca_pem, how):
    st = LocalStore(tmp_path / "agent.db")
    st.set_kv("server_url", LAN)
    st.close()
    if how == "old_version":
        (tmp_path / CA_PIN_NAME).write_bytes(ca_pem.read_bytes())
    else:
        start.pin_server_ca(tmp_path, str(ca_pem), "")
    assert _client(tmp_path, REMOTE).verify_tls is True
    lan = _client(tmp_path, LAN)
    assert lan.verify_tls is not True and lan.store.get_kv(CA_PIN_HOST_KEY) == "192.168.1.10"
