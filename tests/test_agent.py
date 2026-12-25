import datetime as dt
import os
import socket
import struct
import tempfile
from pathlib import Path

os.environ.setdefault("OGK_DB", f"sqlite:///{tempfile.mkdtemp()}/t_agent.db")
os.environ.setdefault("OGK_KEY", f"{tempfile.mkdtemp()}/k_agent.pem")

import pytest
from fastapi.testclient import TestClient

import app.main as app_main


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    app_main._hits.clear()

from agent.app_controller import AppController, file_sha256
from agent.config import second_level_domain
from agent.dns_proxy import (
    DNSProxyServer,
    classify_domain,
    decide_domain,
    load_catalog,
    parse_dns_question,
)
from agent.local_store import LocalStore
from agent.net_client import AgentNetClient, is_offline_policy_expired, verify_policy_signature
from agent.screen_time import ScreenTimeTracker
from app.main import app


def _build_dns_query(domain: str, qtype: int = 1) -> bytes:
    header = struct.pack("!HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(p)]) + p.encode("ascii") for p in domain.split(".")) + b"\x00"
    return header + qname + struct.pack("!HH", qtype, 1)


def test_catalog_has_200_plus_and_6_categories():
    cat = load_catalog()
    assert len(cat) >= 200
    assert set(cat.values()) == {"education", "entertainment", "social", "games", "inappropriate", "unclassified"}


def test_second_level_domain_nt2():
    assert second_level_domain("www.youtube.com") == "youtube.com"
    assert second_level_domain("sub.lms.hcmus.edu.vn") == "hcmus.edu.vn"


def test_dns_nt6_permanent_exempt():
    cat = load_catalog()
    pol = {"web": {"education": "block", "inappropriate": "block"}, "safesearch": True, "exempt": []}
    assert decide_domain("111.gov.vn", pol, cat)[0] == "allow"
    assert decide_domain("portal.moet.gov.vn", pol, cat)[0] == "allow"
    assert decide_domain("school.edu.vn", pol, cat)[0] == "allow"


def test_dns_doh_blocked():
    cat = load_catalog()
    pol = {"web": {"unclassified": "allow"}, "safesearch": False, "exempt": []}
    assert decide_domain("dns.google", pol, cat) == ("block", "doh_endpoint")
    assert decide_domain("mozilla.cloudflare-dns.com", pol, cat) == ("block", "doh_endpoint")


def test_dns_safesearch_rewrite():
    cat = load_catalog()
    pol = {"web": {"unclassified": "allow"}, "safesearch": True, "exempt": []}
    act, target = decide_domain("www.google.com", pol, cat)
    assert act == "safesearch" and target == "forcesafesearch.google.com"


def test_dns_subdomain_block_and_classify():
    cat = load_catalog()
    pol = {"web": {"inappropriate": "block", "education": "allow"}, "safesearch": False, "exempt": []}
    assert classify_domain("sub.adult-test-01.example", cat) == "inappropriate"
    assert decide_domain("sub.adult-test-01.example", pol, cat) == ("block", "inappropriate")
    assert decide_domain("khanacademy.org", pol, cat) == ("allow", "education")


def test_dns_proxy_packet_nxdomain_and_safesearch():
    pol = {"web": {"inappropriate": "block"}, "safesearch": True, "exempt": []}
    logged = []
    srv = DNSProxyServer(
        get_policy=lambda: pol,
        on_event=lambda t, s, d: logged.append((t, s)),
        listen_port=0,
    )
    resp = srv.handle_packet(_build_dns_query("adult-test-01.example"))
    flags = struct.unpack("!H", resp[2:4])[0]
    assert (flags & 0x0F) == 3  # NXDOMAIN

    resp2 = srv.handle_packet(_build_dns_query("www.google.com"))
    flags2 = struct.unpack("!H", resp2[2:4])[0]
    assert (flags2 & 0x0F) == 0  # NOERROR + SafeSearch A record
    assert parse_dns_question(resp2)[0] == "www.google.com"
    assert ("blocked_domain", "adult-test-01.example") in logged
    assert ("domain_query", "google.com") in logged


def test_app_controller_sha256_rename_detection():
    d = tempfile.mkdtemp()
    fake_exe = Path(d) / "renamed_notepad.exe"
    fake_exe.write_bytes(b"MZ-test-binary-payload-123")
    h = file_sha256(str(fake_exe))
    pol = {
        "daily_limit_min": 120,
        "apps": [{"name": "Game", "exe": "game.exe", "sha256": h, "group": "game", "enabled": False}],
        "groups": {"game": {"days": "1111111", "start": "00:00", "end": "23:59", "limit_min": 60}},
    }
    ctrl = AppController()
    allowed, reason, app_info = ctrl.check_process(pol, "renamed_notepad.exe", exe_path=str(fake_exe))
    assert not allowed and reason == "disabled" and app_info["exe"] == "game.exe"


def test_app_controller_schedule_matrix_7x48():
    mon_10am = dt.datetime(2026, 12, 7, 10, 15)  # Monday, slot 20
    row = ["0"] * 48
    matrix = ["".join(row) for _ in range(7)]
    pol = {
        "daily_limit_min": 120,
        "schedule_matrix": matrix,
        "apps": [{"name": "Toán", "exe": "math.exe", "sha256": "", "group": "study", "enabled": True}],
        "groups": {"study": {"days": "1111111", "start": "00:00", "end": "23:59", "limit_min": 0}},
    }
    ctrl = AppController()
    allowed, reason, _ = ctrl.check_process(pol, "math.exe", now_local=mon_10am)
    assert not allowed and reason == "schedule_closed"

    row[20] = "1"
    pol["schedule_matrix"][0] = "".join(row)
    allowed2, _, _ = ctrl.check_process(pol, "math.exe", now_local=mon_10am)
    assert allowed2


def test_app_controller_daily_and_group_limits():
    ctrl = AppController()
    pol = {
        "daily_limit_min": 60,
        "apps": [{"name": "Video", "exe": "video.exe", "sha256": "", "group": "fun", "enabled": True}],
        "groups": {"fun": {"days": "1111111", "start": "00:00", "end": "23:59", "limit_min": 30}},
    }
    ok, reason, _ = ctrl.check_process(pol, "video.exe", used_today_min=35, group_used_min={"fun": 30})
    assert not ok and reason == "group_limit"
    ok2, reason2, _ = ctrl.check_process(pol, "video.exe", used_today_min=60, group_used_min={"fun": 10})
    assert not ok2 and reason2 == "daily_limit"


def test_screen_time_monotonic_and_clock_rollback():
    mono = [100.0]
    wall = [1_700_000_000.0]
    tr = ScreenTimeTracker(monotonic_fn=lambda: mono[0], wall_fn=lambda: wall[0], idle_fn=lambda: 0.0)
    mono[0] += 60.0
    wall[0] -= 10800.0  # Bé lùi đồng hồ 3 giờ
    evs = tr.tick(locked=False, daily_limit_min=90)
    assert int(tr.used_today_sec) == 60
    assert any(t == "clock_anomaly" for t, _ in evs)


def test_screen_time_idle_pause():
    mono = [100.0]
    idle = [400.0]  # > 300s idle
    tr = ScreenTimeTracker(monotonic_fn=lambda: mono[0], wall_fn=lambda: 1000.0, idle_fn=lambda: idle[0])
    mono[0] += 120.0
    tr.tick(locked=False, daily_limit_min=90)
    assert tr.used_today_sec == 0.0


def test_screen_time_warnings_and_grace_period():
    mono = [0.0]
    wall = [0.0]
    tr = ScreenTimeTracker(grace_period_sec=60, monotonic_fn=lambda: mono[0], wall_fn=lambda: wall[0], idle_fn=lambda: 0.0)
    tr.used_today_sec = 50 * 60   # một nhịp thật chỉ dài vài giây nên nạp sẵn số phút đã dùng
    evs1 = tr.tick(locked=False, daily_limit_min=60)
    assert ("quota_warning", "10m") in evs1

    tr.used_today_sec = 60 * 60
    evs2 = tr.tick(locked=False, daily_limit_min=60)
    assert ("quota_warning", "grace_60s") in evs2
    assert not any(t == "locked" for t, _ in evs2)

    mono[0] += 60; wall[0] += 60
    evs3 = tr.tick(locked=False, daily_limit_min=60)
    assert ("locked", "daily_limit") in evs3


def test_local_store_offline_queue_and_wipe():
    d = tempfile.mkdtemp()
    st = LocalStore(Path(d) / "agent.db")
    st.enqueue_event("ev_000001", "app_stop", subject="math.exe", duration_sec=120)
    st.enqueue_event("ev_000001", "app_stop", subject="math.exe", duration_sec=120)
    assert len(st.peek_events()) == 1
    st.ack_events(["ev_000001"])
    assert len(st.peek_events()) == 0
    st.enqueue_event("ev_000002", "domain_query", subject="khanacademy.org")
    st.wipe_local()
    assert len(st.peek_events()) == 0
    st.close()


def test_offline_policy_expiry_check():
    old_ts = (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(days=10)).isoformat()
    assert is_offline_policy_expired(old_ts, max_days=7)
    fresh_ts = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat()
    assert not is_offline_policy_expired(fresh_ts, max_days=7)


def test_policy_signature_rejects_tampering():
    import base64
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization as ser

    k = Ed25519PrivateKey.generate()
    pub = base64.b64encode(k.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)).decode()
    pol = {"version": 1, "daily_limit_min": 60}
    from agent.net_client import canonical_json
    sig = base64.b64encode(k.sign(canonical_json(pol))).decode()
    assert verify_policy_signature(pol, sig, pub)
    assert not verify_policy_signature({**pol, "daily_limit_min": 999}, sig, pub)


def test_integration_agent_refresh_and_unblock_domain():
    import re
    c = TestClient(app)
    c.post("/register", data={"email": "agentint@b.vn", "password": "matkhau-dai-123"}, follow_redirects=False)
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', c.get("/dashboard").text).group(1)
    r = c.post("/children", data={"csrf": t, "name": "Bé Bình", "age": 9}, follow_redirects=True)
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1))
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', r.text).group(1)
    code = re.search(r'class="code">([A-Z0-9]{8})', c.post(f"/children/{cid}/enroll", data={"csrf": t}, follow_redirects=True).text).group(1)

    st = LocalStore(Path(tempfile.mkdtemp()) / "a.db")
    net = AgentNetClient("http://testserver", st)
    net.client = c  # Dùng TestClient của FastAPI làm transport
    dev = net.enroll(code, "fp-int")
    assert dev["expires_in"] == 900 and dev["refresh_token"]
    assert net.refresh_access_token()
    pol = net.fetch_and_verify_policy()
    assert pol["version"] == 1

    st.enqueue_event("ev_int_0001", "domain_query", subject="khanacademy.org")
    assert net.flush_events() == 1
    req_res = net.send_request("unblock_domain", "Trang học tập của em", subject="olm.vn")
    c.post(f"/requests/{req_res['request_id']}/answer", data={"csrf": t, "decision": "approve"})
    pol2 = net.fetch_and_verify_policy()
    assert "olm.vn" in pol2["exempt"]
    st.close()


def test_integration_schedule_matrix_and_csv_export():
    import re
    c = TestClient(app)
    c.post("/register", data={"email": "sched@b.vn", "password": "matkhau-dai-123"}, follow_redirects=False)
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', c.get("/dashboard").text).group(1)
    r = c.post("/children", data={"csrf": t, "name": "Bé Chi", "age": 10}, follow_redirects=True)
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1))
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', r.text).group(1)

    c.post(f"/children/{cid}/schedule", data={"csrf": t, "row_0": "1" * 48})
    csv_resp = c.get(f"/children/{cid}/report.csv")
    assert csv_resp.status_code == 200 and "Loai,Ten,Gia_tri" in csv_resp.text


def test_tray_ipc_token_auto_resolution():
    import httpx
    from agent.service import AgentRunner
    from agent.tray_ui import resolve_ipc_token

    tmp_dir = Path(tempfile.mkdtemp())
    runner = AgentRunner(data_dir=tmp_dir, dns_port=0, ipc_port=0)
    runner._start_ipc()
    try:
        tok = resolve_ipc_token(data_dir=tmp_dir)
        assert tok and tok == runner.ipc_token
        base = f"http://127.0.0.1:{runner.bound_ipc_port}"
        with httpx.Client(trust_env=False, timeout=2.0) as cli:
            assert cli.get(f"{base}/status").status_code == 403
            ok = cli.get(f"{base}/status", headers={"X-IPC-Token": tok})
            assert ok.status_code == 200
            body = ok.json()
        assert body["daily_limit_min"] == 120 and "group_used_min" in body
    finally:
        runner.stop()


def test_app_controller_duration_multiprocess_and_group_quota():
    mono = [1000.0]
    ctrl = AppController(monotonic_fn=lambda: mono[0])
    pol = {
        "daily_limit_min": 180,
        "apps": [{"name": "Video", "exe": "video.exe", "sha256": "", "group": "fun", "enabled": True}],
        "groups": {"fun": {"days": "1111111", "start": "00:00", "end": "23:59", "limit_min": 2}},
    }
    stopped: list[tuple[str, int]] = []
    terminated = [0]

    def _procs():
        return [
            {"pid": 101, "name": "video.exe", "exe": "", "terminate": lambda: terminated.__setitem__(0, terminated[0] + 1)},
            {"pid": 102, "name": "video.exe", "exe": "", "terminate": lambda: terminated.__setitem__(0, terminated[0] + 1)},
        ]

    now_ok = dt.datetime(2026, 12, 10, 15, 0)
    ctrl.enforce_once(pol, locked=False, used_today_min=0, now_local=now_ok, on_stop=lambda e, d: stopped.append((e, d)), processes=_procs())
    mono[0] += 70.0
    ctrl.flush_running_apps(lambda e, d: stopped.append((e, d)), min_chunk_sec=60)
    assert stopped == [("video.exe", 70)]

    mono[0] += 50.0  # Tổng cộng 120s = 2 phút (không bị nhân đôi bởi 2 PID)
    ctrl.enforce_once(pol, locked=False, used_today_min=1, now_local=now_ok, on_stop=lambda e, d: stopped.append((e, d)), processes=[])
    assert stopped == [("video.exe", 70), ("video.exe", 50)]
    assert ctrl.group_used_min()["fun"] == 2

    # Mở lại khi đã chạm hạn mức nhóm 2 phút -> bị chặn tự động
    blocked = ctrl.enforce_once(pol, locked=False, used_today_min=2, now_local=now_ok, processes=_procs())
    assert len(blocked) == 2 and blocked[0] == ("video.exe", "group_limit")
    assert terminated[0] == 2


def test_daily_state_persistence_and_safe_rollover():
    tmp_dir = Path(tempfile.mkdtemp())
    st = LocalStore(tmp_dir / "agent.db")
    st.save_daily_state("2026-12-10", used_sec=1500.5, extra_min=20, locked=True, locked_by_quota=True, group_sec={"fun": 600.0})
    loaded = st.load_daily_state("2026-12-10")
    assert loaded["used_sec"] == 1500.5 and loaded["extra_min"] == 20 and loaded["group_sec"]["fun"] == 600.0
    next_day = st.load_daily_state("2026-12-11")
    assert next_day["used_sec"] == 0.0 and next_day["extra_min"] == 0 and not next_day["locked"]
    st.close()

    # Bước qua 00:00 hợp lệ -> phát day_rollover và reset giờ
    t0 = dt.datetime(2026, 12, 10, 23, 59, 30).timestamp()
    mono = [10.0]
    wall = [t0]
    tr = ScreenTimeTracker(monotonic_fn=lambda: mono[0], wall_fn=lambda: wall[0], idle_fn=lambda: 0.0, initial_used_sec=3000.0)
    mono[0] += 60.0
    wall[0] += 60.0  # 00:00:30 ngày hôm sau
    evs = tr.tick(locked=False, daily_limit_min=120)
    assert any(t == "day_rollover" for t, _ in evs)
    assert int(tr.used_today_sec) == 60


def test_dns_limit_and_locked_enforcement():
    cat = load_catalog()
    pol = {
        "web": {"entertainment": "limit", "education": "allow", "inappropriate": "block"},
        "safesearch": True,
        "exempt": ["olm.vn"],
    }
    open_state = {"locked": False, "daily_exhausted": False, "fun_blocked": False}
    assert decide_domain("www.youtube.com", pol, cat, open_state)[0] == "safesearch"
    assert decide_domain("netflix.com", pol, cat, open_state) == ("allow", "entertainment")

    fun_out = {"locked": False, "daily_exhausted": False, "fun_blocked": True}
    assert decide_domain("www.youtube.com", pol, cat, fun_out) == ("block", "entertainment_limit")
    assert decide_domain("netflix.com", pol, cat, fun_out) == ("block", "entertainment_limit")
    assert decide_domain("khanacademy.org", pol, cat, fun_out) == ("allow", "education")

    locked_state = {"locked": True, "daily_exhausted": True, "fun_blocked": True}
    assert decide_domain("khanacademy.org", pol, cat, locked_state) == ("block", "device_locked")
    assert decide_domain("111.gov.vn", pol, cat, locked_state) == ("allow", "nt6_exempt")
    assert decide_domain("hcmus.edu.vn", pol, cat, locked_state) == ("allow", "nt6_exempt")
    assert decide_domain("olm.vn", pol, cat, locked_state) == ("allow", "parent_exempt")

    # Chặn thủ công (custom_block) chặn cả tên miền con, nhưng không vượt qua NT6 và exempt
    pol_cb = {**pol, "custom_block": ["khanacademy.org", "111.gov.vn", "olm.vn"]}
    assert decide_domain("vi.khanacademy.org", pol_cb, cat, open_state) == ("block", "parent_block")
    assert decide_domain("111.gov.vn", pol_cb, cat, open_state) == ("allow", "nt6_exempt")
    assert decide_domain("olm.vn", pol_cb, cat, open_state) == ("allow", "parent_exempt")


def test_command_dedup_and_quota_auto_unlock():
    from agent.service import AgentRunner

    tmp_dir = Path(tempfile.mkdtemp())
    runner = AgentRunner(data_dir=tmp_dir, dns_port=0, ipc_port=0)
    try:
        runner.policy = {"daily_limit_min": 60, "web": {}, "apps": [], "safesearch": True, "exempt": []}
        runner.tracker.used_today_sec = 3600.0
        runner.locked = True
        runner._locked_by_quota = True

        cmd = {"cmd_id": 99, "type": "add_time", "minutes": 15}
        runner._apply_command(cmd)
        runner._apply_command(cmd)  # Gửi trùng qua cả WS lẫn Heartbeat không được cộng đôi
        assert runner.extra_min == 15
        assert not runner.locked
    finally:
        runner.stop()


def test_ipc_report_audit_alerts_and_tray_formatters():
    import re
    import httpx
    from agent.service import AgentRunner
    from agent.tray_ui import format_alert_message, format_audit_text, format_report_text

    c = TestClient(app)
    c.post("/register", data={"email": "traynt5@b.vn", "password": "matkhau-dai-123"}, follow_redirects=False)
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', c.get("/dashboard").text).group(1)
    r = c.post("/children", data={"csrf": t, "name": "Bé Minh", "age": 12}, follow_redirects=True)
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1))
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', r.text).group(1)
    code = re.search(r'class="code">([A-Z0-9]{8})', c.post(f"/children/{cid}/enroll", data={"csrf": t}, follow_redirects=True).text).group(1)

    tmp_dir = Path(tempfile.mkdtemp())
    runner = AgentRunner(server_url="http://testserver", data_dir=tmp_dir, dns_port=0, ipc_port=0)
    runner.net.client = c
    runner.net.enroll(code, "fp-tray-nt5")
    runner._on_dns_event("blocked_domain", "tiktok.com", "social")
    runner.record_alert("quota_warning", subject="5m")
    runner._start_ipc()
    try:
        base = f"http://127.0.0.1:{runner.bound_ipc_port}"
        hdr = {"X-IPC-Token": runner.ipc_token}

        with httpx.Client(trust_env=False, timeout=2.0) as cli:
            st = cli.get(f"{base}/status", headers=hdr).json()
            assert len(st["alerts"]) == 2
            assert st["alerts"][0]["kind"] == "blocked_domain" and st["alerts"][0]["subject"] == "tiktok.com"
            assert "tiktok.com" in format_alert_message(st["alerts"][0])
            assert "5m" in format_alert_message(st["alerts"][1])

            rep = cli.get(f"{base}/report", headers=hdr).json()
            assert not rep["offline"] and "daily_limit_min" in rep
            assert "Hôm nay đã dùng:" in format_report_text(rep)

            aud = cli.get(f"{base}/audit", headers=hdr).json()
            assert not aud["offline"] and len(aud["items"]) >= 1
            assert "device_enrolled" in format_audit_text(aud["items"])
    finally:
        runner.stop()
