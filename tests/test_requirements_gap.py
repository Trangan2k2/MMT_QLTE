"""Kiểm thử các chỗ từng lệch đề: chống tua đồng hồ, biểu tượng khay, TLS ghim CA, mã hóa, ACL, vai trò admin."""
import csv
import datetime as dt
import os
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import text

import app.main as app_main
from agent import service as agent_service
from agent.config import DEFAULT_DATA_DIR
from agent.dns_proxy import DNSProxyServer, decide_domain, load_catalog
from agent.local_store import LocalStore
from agent.net_client import AgentNetClient
from agent.screen_time import ScreenTimeTracker
from agent.service import AgentRunner
from agent.win_acl import acl_commands, harden_data_dir

ROOT = Path(__file__).resolve().parent.parent
NOON = dt.datetime(2026, 12, 26, 12, 0)


def make_tracker(used=0.0):
    mono, wall = [0.0], [NOON.timestamp()]
    tr = ScreenTimeTracker(monotonic_fn=lambda: mono[0], wall_fn=lambda: wall[0], idle_fn=lambda: 0.0, initial_used_sec=used)
    return tr, mono, wall


def server_iso(local: dt.datetime) -> str:
    return dt.datetime.fromtimestamp(local.timestamp(), dt.timezone.utc).isoformat()


# ---------- F1 / M6: đồng hồ ----------
def test_forward_clock_jump_does_not_reset_quota():
    tr, mono, wall = make_tracker(used=7000)
    mono[0] += 2; wall[0] += 86400
    assert "clock_anomaly" in dict(tr.tick(False, 120))
    mono[0] += 2; wall[0] += 2
    assert "day_rollover" not in dict(tr.tick(False, 120))
    assert tr.used_today_sec == 7004
    assert tr.now_local().date() == NOON.date()


def test_sleep_gap_is_not_counted_as_usage():
    tr, mono, wall = make_tracker(used=60)
    mono[0] += 8 * 3600; wall[0] += 8 * 3600
    tr.tick(False, 120)
    assert tr.used_today_sec == 60


def test_warnings_repeat_after_extra_time():
    tr, mono, wall = make_tracker(used=119 * 60)
    tr.tick(False, 120)
    tr.tick(False, 120, extra_min=15)
    tr.used_today_sec = 126 * 60
    assert ("quota_warning", "10m") in tr.tick(False, 120, extra_min=15)


@pytest.mark.parametrize("shift_days", [1, -1])
def test_restart_with_wrong_date_restores_counters_after_server_sync(tmp_path, shift_days):
    today = dt.date.today()
    real_day = today - dt.timedelta(days=shift_days)   # đồng hồ máy đang lệch shift_days so với ngày thật
    st = LocalStore(tmp_path / "agent.db")
    st.save_daily_state(real_day.isoformat(), used_sec=7000, extra_min=5, locked=True, locked_by_quota=True, group_sec={"game": 600.0})
    st.close()
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    try:
        assert r.tracker.used_today_sec == 0
        r._sync_clock(server_iso(dt.datetime.combine(real_day, dt.time(12))))
        assert r.tracker.current_day == real_day
        assert r.tracker.used_today_sec == 7000 and r.extra_min == 5 and r.locked and r._locked_by_quota
        assert r.apps.group_used_sec["game"] == 600.0
        r._sync_clock(server_iso(dt.datetime.combine(real_day, dt.time(12))))
        assert [e["type"] for e in r.store.peek_events()] == ["clock_anomaly"]   # không lặp mỗi nhịp tim
    finally:
        r.stop()


def test_new_real_day_starts_from_zero(tmp_path):
    today = dt.date.today()
    st = LocalStore(tmp_path / "agent.db")
    st.save_daily_state((today - dt.timedelta(days=1)).isoformat(), used_sec=7000)
    st.close()
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    try:
        r._sync_clock(server_iso(dt.datetime.now()))
        assert r.tracker.used_today_sec == 0 and r.tracker.current_day == today
    finally:
        r.stop()


# ---------- NT1 / F5: giao diện và biểu tượng ----------
def _service_runner(tmp_path, launch):
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0, require_tray=True, launch_tray_fn=launch)
    r.net.flush_events = lambda: 0
    return r


def test_service_uses_idle_time_reported_by_tray(tmp_path):
    r = _service_runner(tmp_path, lambda _d: os.getpid())   # tiến trình test đóng vai giao diện do service mở
    r._start_ipc()
    try:
        assert r._idle_seconds() == float("inf")
        r._check_tray()
        post = lambda body: httpx.post(f"http://127.0.0.1:{r.bound_ipc_port}/tray", json=body,
                                       headers={"X-IPC-Token": r.ipc_token}, trust_env=False)
        assert post({"icon_visible": True, "idle_sec": 12}).status_code == 204
        assert r._idle_seconds() == 12
        post({"icon_visible": True, "idle_sec": 1, "session_locked": True})
        assert r._idle_seconds() == float("inf")
    finally:
        r.stop()


def test_service_relaunches_tray_then_stops_itself(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(agent_service.time, "monotonic", lambda: clock[0])
    launches = []
    r = _service_runner(tmp_path, lambda d: launches.append(d) or "error")
    for _ in range(200):
        r._check_tray(); clock[0] += 2
        if r.stop_event.is_set(): break
    assert r.stop_event.is_set() and len(launches) >= 2
    assert [e["subject"] for e in r.store.peek_events()] == ["no_tray_icon"]
    r.stop()


def test_service_waits_when_nobody_is_logged_in(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(agent_service.time, "monotonic", lambda: clock[0])
    r = _service_runner(tmp_path, lambda _d: "no_session")
    for _ in range(300):
        r._check_tray(); clock[0] += 2
    assert not r.stop_event.is_set()
    r.stop()


def test_run_loop_stops_cleanly_from_inside(tmp_path):
    r = AgentRunner(server_url="http://127.0.0.1:9", data_dir=tmp_path, dns_port=0, ipc_port=0)
    t = threading.Thread(target=r.run_forever, daemon=True)
    t.start(); time.sleep(0.3)
    r.stop_event.set(); t.join(5)
    assert not t.is_alive()
    r.stop()


# ---------- F5: TLS ghim CA ----------
@pytest.fixture(scope="module")
def tls_server(tmp_path_factory):
    d = tmp_path_factory.mktemp("tls")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_lab_cert.py"), "127.0.0.1", "localhost"], cwd=d, check=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app_main.app, host="127.0.0.1", port=port, log_level="error",
                                        ssl_certfile=str(d / "certs/server.pem"), ssl_keyfile=str(d / "certs/server_key.pem")))
    t = threading.Thread(target=srv.run, daemon=True); t.start()
    while not srv.started: time.sleep(0.05)
    yield f"https://127.0.0.1:{port}", d / "certs" / "ca.pem"
    srv.should_exit = True; t.join(5)


def _enrolled_code(email):
    c = TestClient(app_main.app)
    c.post("/register", data={"email": email, "password": "matkhau-dai-123"})
    csrf = lambda h: re.search(r'name="csrf" value="([0-9a-f]+)"', h).group(1)
    r = c.post("/children", data={"csrf": csrf(c.get("/dashboard").text), "name": "Bé Na", "age": 8})
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1))
    page = c.post(f"/children/{cid}/enroll", data={"csrf": csrf(r.text)}).text
    return c, cid, csrf(r.text), re.search(r'class="code">([A-Z0-9]{8})', page).group(1)


def test_pinned_ca_allows_https_and_websocket_lock(tls_server, tmp_path):
    url, ca = tls_server
    c, cid, csrf, code = _enrolled_code("tls@b.vn")
    (tmp_path / "server_ca.pem").write_bytes(ca.read_bytes())
    r = AgentRunner(server_url=url, data_dir=tmp_path, dns_port=0, ipc_port=0)
    r.net.enroll(code, "fp-tls")
    t = threading.Thread(target=r.run_forever, daemon=True); t.start()
    try:
        did = int(r.store.get_kv("device_id"))
        deadline = time.monotonic() + 10
        while did not in app_main.live and time.monotonic() < deadline: time.sleep(0.05)
        assert did in app_main.live
        httpx.post(f"{url}/children/{cid}/command", data={"csrf": csrf, "type": "lock"},
                   cookies=dict(c.cookies), verify=r.net.verify_tls, trust_env=False)
        deadline = time.monotonic() + 5
        while not r.locked and time.monotonic() < deadline: time.sleep(0.05)
        assert r.locked
    finally:
        r.stop_event.set(); t.join(5); r.stop()


@pytest.mark.parametrize("pin", ["none", "other_ca"])
def test_unpinned_or_wrong_ca_is_refused(tls_server, tmp_path, pin):
    url, _ca = tls_server
    if pin == "other_ca":
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_lab_cert.py"), "127.0.0.1"], cwd=tmp_path, check=True)
        (tmp_path / "server_ca.pem").write_bytes((tmp_path / "certs" / "ca.pem").read_bytes())
    net = AgentNetClient(url, LocalStore(tmp_path / "agent.db"))
    with pytest.raises(httpx.ConnectError, match="CERTIFICATE_VERIFY_FAILED"):
        net.client.get("/healthz")


# ---------- F5: mã hóa, ACL, phân quyền ----------
def test_agent_tokens_are_encrypted_at_rest(tmp_path):
    st = LocalStore(tmp_path / "agent.db")
    st.set_kv("refresh_token", "bi-mat-refresh")
    raw = st.conn.execute("SELECT v FROM kv WHERE k='refresh_token'").fetchone()[0]
    assert raw.startswith("enc1:") and "bi-mat" not in raw
    st.close()
    assert LocalStore(tmp_path / "agent.db").get_kv("refresh_token") == "bi-mat-refresh"
    (tmp_path / "agent.key").unlink()   # chép riêng agent.db sang máy khác thì không dùng được token
    assert LocalStore(tmp_path / "agent.db").get_kv("refresh_token") == ""


def test_child_name_and_reason_are_encrypted_in_server_db():
    _c, cid, _csrf, code = _enrolled_code("enc@b.vn")
    c = TestClient(app_main.app)
    tok = c.post("/api/device/enroll", json={"code": code, "fingerprint": "x", "name": "PC"}).json()["token"]
    rid = c.post("/api/device/requests", headers={"Authorization": f"Bearer {tok}"},
                 json={"kind": "more_time", "minutes": 10, "reason": "Con làm bài nhóm"}).json()["request_id"]
    with app_main.SessionLocal() as db:
        name = db.execute(text("SELECT name FROM children WHERE id=:i"), {"i": cid}).scalar()
        reason = db.execute(text("SELECT reason FROM requests WHERE id=:i"), {"i": rid}).scalar()
        assert name.startswith("enc1:") and reason.startswith("enc1:")
        assert db.get(app_main.Child, cid).name == "Bé Na" and db.get(app_main.Req, rid).reason == "Con làm bài nhóm"


def test_migration_adds_role_to_old_database(tmp_path):
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE parents (id INTEGER PRIMARY KEY, email VARCHAR(120), pw_hash VARCHAR, failed INTEGER, locked_until DATETIME)")
    con.execute("INSERT INTO parents VALUES (1, 'cu@b.vn', 'x', 0, NULL)"); con.commit(); con.close()
    code = "from app.models import migrate, SessionLocal, Parent\nmigrate(); migrate()\nprint(SessionLocal().get(Parent, 1).role)"
    env = {**__import__("os").environ, "OGK_DB": f"sqlite:///{db}"}
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "parent"


def test_admin_role_sees_system_numbers_but_not_child_data():
    c, cid, _csrf, _code = _enrolled_code("phuhuynh-role@b.vn")
    assert c.get("/admin").status_code == 404
    with app_main.SessionLocal() as db:
        db.add(app_main.Parent(email="admin@b.vn", pw_hash=app_main.hash_pw("matkhau-admin-1"), role="admin"))
        victim = db.query(app_main.Parent).filter_by(email="phuhuynh-role@b.vn").one()
        victim.locked_until = app_main.now() + dt.timedelta(minutes=15); vid = victim.id; db.commit()
    a = TestClient(app_main.app)
    html = a.post("/login", data={"email": "admin@b.vn", "password": "matkhau-admin-1"}).text
    assert "Quản trị hệ thống" in html and "Bé Na" not in html
    assert a.get(f"/children/{cid}").status_code == 404
    csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)
    a.post(f"/admin/unlock/{vid}", data={"csrf": csrf})
    with app_main.SessionLocal() as db:
        assert db.get(app_main.Parent, vid).locked_until is None


def test_acl_locks_down_default_dir_only(tmp_path):
    calls = []
    run = lambda cmd, **_k: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", "")
    assert harden_data_dir(tmp_path, platform="win32", is_admin=True, run_fn=run) is False and not calls
    assert harden_data_dir(DEFAULT_DATA_DIR, platform="win32", is_admin=True, run_fn=run) is True
    assert calls == acl_commands(DEFAULT_DATA_DIR)
    assert "/inheritance:r" in calls[0] and not any("545:F" in x or "545:(OI)" in x for c in calls for x in c)


# ---------- F2: bộ tên miền kiểm thử ----------
@pytest.mark.parametrize("column,state", [("trong_gio", None), ("het_han_muc", {"daily_exhausted": True})])
def test_domain_dataset(column, state):
    rows = list(csv.DictReader(open(ROOT / "tests" / "data_domains.csv", encoding="utf-8")))
    assert len(rows) == 60 and sum(r["nhom"] == "giao_duc" for r in rows) == 20
    pol, cat = app_main.default_policy(8), load_catalog()
    wrong = [r["ten_mien"] for r in rows
             if ("chan" if decide_domain(r["ten_mien"], pol, cat, state)[0] == "block" else "cho_phep") != r[column]]
    assert wrong == []


def test_upstream_failure_is_servfail_not_fake_block():
    proxy = DNSProxyServer(get_policy=lambda: {"web": {}}, listen_port=0, upstream_host="127.0.0.1", upstream_port=9)
    proxy._forward_upstream = lambda _pkt: None
    proxy.start()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(3)
            s.sendto(b"\x01\x02\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x06python\x03org\x00\x00\x01\x00\x01", ("127.0.0.1", proxy.bound_port))
            assert s.recv(512)[3] & 15 == 2
    finally:
        proxy.stop()


def test_time_warning_does_not_hold_back_lock_screen(monkeypatch):
    """Cửa sổ nhắc giờ chưa được bấm «Đã hiểu» thì màn hình khóa vẫn phải hiện khi hết ân hạn."""
    tk = pytest.importorskip("tkinter")
    from agent import tray_ui
    try:
        tk.Tk().destroy()
    except tk.TclError:
        pytest.skip("không có màn hình")
    status = {"used_sec": 600, "daily_limit_min": 10, "locked": False,
              "alerts": [{"id": 1, "kind": "quota_warning", "subject": "grace_60s"}]}

    class Reply:
        status_code = 200

        def json(self):
            return dict(status)

    monkeypatch.setattr(tray_ui.TrayApp, "_ipc_get", lambda _s, _p: Reply())
    monkeypatch.setattr(tray_ui.TrayApp, "_ipc_post", lambda _s, _p, _d: None)
    app = tray_ui.TrayApp(ipc_token="t", require_icon=False)
    seen = {}

    def check():
        seen.update(lock=app._lock_win is not None, warning=app._time_warning is not None)
        app.root.destroy()

    app.root.after(600, lambda: seen.update(first=app._time_warning is not None) or status.update(locked=True, lock_reason="quota"))
    app.root.after(2500, check)
    app.run()
    assert seen == {"first": True, "lock": True, "warning": False}
