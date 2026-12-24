"""Kiểm thử hồi quy cho 3 nhóm lỗi thực tế trên Agent Windows: đếm giờ, lọc DNS IPv6/SafeSearch và gửi yêu cầu IPC."""
import re
import struct
import httpx
from fastapi.testclient import TestClient

from app.main import app
from agent.dns_proxy import DNSProxyServer
from agent.local_store import LocalStore
from agent.service import AgentRunner
from agent.screen_time import calc_idle_millis_u32
from agent.start import check_ipc_state, is_ipc_running
from agent.tray_ui import normalize_domain_input, normalize_exe_input


def _build_dns_query(domain: str, qtype: int = 1) -> bytes:
    header = struct.pack("!HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(lbl)]) + lbl.encode("ascii") for lbl in domain.split(".")) + b"\x00"
    return header + qname + struct.pack("!HH", qtype, 1)


def _setup_parent_and_pair(c: TestClient, email: str):
    c.post("/register", data={"email": email, "password": "matkhau-dai-123"}, follow_redirects=False)
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', c.get("/dashboard").text).group(1)
    r = c.post("/children", data={"csrf": t, "name": "Bé Khoa", "age": 11}, follow_redirects=True)
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1))
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', r.text).group(1)
    code = re.search(
        r'class="code">([A-Z0-9]{8})',
        c.post(f"/children/{cid}/enroll", data={"csrf": t}, follow_redirects=True).text,
    ).group(1)
    dev = c.post("/api/device/enroll", json={"code": code, "fingerprint": "fp-win", "name": "PC-Ban-Toi"}).json()
    return cid, t, dev


def test_heartbeat_syncs_screen_time_even_without_configured_apps():
    c = TestClient(app)
    cid, _t, dev = _setup_parent_and_pair(c, "hbsync@b.vn")
    hdr = {"Authorization": "Bearer " + dev["token"]}

    # Hồ sơ mới chưa có app nào trong policy["apps"], chỉ gửi heartbeat used_today_sec = 960s (16 phút)
    r1 = c.post("/api/device/heartbeat", headers=hdr, json={"policy_version": 1, "used_today_sec": 960})
    assert r1.status_code == 200

    rep1 = c.get("/api/device/me/report", headers=hdr).json()
    assert rep1["used_today"] == 16
    assert rep1["week"][-1]["min"] == 16
    assert "16p" in c.get(f"/children/{cid}?tab=overview").text

    # Heartbeat tiếp theo tăng lên 1500s (25 phút) -> cập nhật thành 25, không bị cộng dồn 16 + 25
    c.post("/api/device/heartbeat", headers=hdr, json={"policy_version": 1, "used_today_sec": 1500})
    rep2 = c.get("/api/device/me/report", headers=hdr).json()
    assert rep2["used_today"] == 25


def test_calc_idle_millis_u32_handles_25_day_sign_bit_and_49_day_wraparound():
    # Mốc ~30 ngày uptime (bit 31 = 1, nếu dùng signed int32 sẽ bị âm)
    tick_30d = 0x9A7EC800
    last_input = tick_30d - 2500
    assert calc_idle_millis_u32(tick_30d, last_input) == 2500

    # Mốc tràn qua 0xFFFFFFFF (49.7 ngày)
    assert calc_idle_millis_u32(500, 0xFFFFFC18) == 1500


def test_dns_safesearch_blocks_aaaa_and_https_records_with_empty_noerror():
    pol = {"web": {"entertainment": "allow"}, "safesearch": True, "exempt": []}
    srv = DNSProxyServer(get_policy=lambda: pol, listen_port=0, upstream_host="127.0.0.1", upstream_port=9)

    # Bản ghi A (qtype=1) -> trả IPv4 SafeSearch (ANCOUNT = 1, RCODE = 0)
    resp_a = srv.handle_packet(_build_dns_query("www.youtube.com", qtype=1))
    flags_a, _qd, an_a = struct.unpack("!HHH", resp_a[2:8])
    assert (flags_a & 0x000F) == 0 and an_a == 1

    # Bản ghi AAAA (qtype=28) và HTTPS (qtype=65) -> trả NOERROR rỗng (ANCOUNT = 0) để chặn đi vòng IPv6/QUIC
    for qtype in (28, 65):
        resp = srv.handle_packet(_build_dns_query("www.youtube.com", qtype=qtype))
        flags, _qd, ancount = struct.unpack("!HHH", resp[2:8])
        assert (flags & 0x000F) == 0
        assert ancount == 0


def test_normalize_domain_and_exe_inputs_and_ipc_request_flow(tmp_path):
    assert normalize_domain_input("  https://www.TikTok.com/foryou?lang=vi ") == "www.tiktok.com"
    assert normalize_domain_input("school.edu.vn/bai-hoc") == "school.edu.vn"
    assert normalize_domain_input("khong co dau cham") == ""
    assert normalize_exe_input(r' "C:\Program Files\Games\RobloxPlayerBeta.exe" ') == "RobloxPlayerBeta.exe"
    assert normalize_exe_input("bad name with spaces.exe") == ""

    c = TestClient(app)
    cid, t, dev = _setup_parent_and_pair(c, "reqfix@b.vn")

    runner = AgentRunner(server_url="http://testserver", data_dir=tmp_path, dns_port=0, ipc_port=0)
    runner.net.client = c
    runner.store.set_kv("access_token", dev["token"])
    runner.store.set_kv("refresh_token", dev["refresh_token"])
    runner._start_ipc()
    base = f"http://127.0.0.1:{runner.bound_ipc_port}"
    hdr = {"X-IPC-Token": runner.ipc_token}
    try:
        dom = normalize_domain_input("https://www.tiktok.com/@abc/video/123")
        with httpx.Client(trust_env=False, timeout=3.0) as cli:
            st = cli.get(f"{base}/status", headers=hdr).json()
            assert "used_sec" in st and "dns_system_active" in st
            r_ok = cli.post(
                f"{base}/request",
                headers=hdr,
                json={"kind": "unblock_domain", "subject": dom, "reason": "Xem clip học tiếng Anh"},
            )
            assert r_ok.status_code == 200 and r_ok.json()["ok"] is True

        live = c.get(f"/children/{cid}/live").json()
        assert live["pending"] == 1 and live["latest_request"]["subject"] == "www.tiktok.com"

        # Thu hồi thiết bị -> gửi yêu cầu tiếp qua IPC nhận thông báo lỗi tiếng Việt rõ ràng
        c.post(f"/children/{cid}/devices/{dev['device_id']}/revoke", data={"csrf": t})
        with httpx.Client(trust_env=False, timeout=3.0) as cli:
            r_rev = cli.post(
                f"{base}/request",
                headers=hdr,
                json={"kind": "more_time", "minutes": 15, "reason": "Xin thêm"},
            )
            assert r_rev.status_code == 502
            assert "thu hồi" in r_rev.json()["error"]
    finally:
        runner.stop()


def test_check_ipc_state_foreign_token_and_saved_server_url_autoload(tmp_path):
    dir1 = tmp_path / "agent1"
    dir2 = tmp_path / "agent2"

    runner1 = AgentRunner(data_dir=dir1, dns_port=0, ipc_port=0)
    runner1._start_ipc()
    port = runner1.bound_ipc_port
    try:
        assert check_ipc_state(port, dir1) == "running"
        assert is_ipc_running(port, dir1) is True

        # Thư mục mới chưa có cùng ipc_token -> phải nhận diện là 'foreign', không được coi là 'running'
        assert check_ipc_state(port, dir2) == "foreign"
        assert is_ipc_running(port, dir2) is False
    finally:
        runner1.stop()

    assert check_ipc_state(port, dir1) == "down"

    # Kiểm tra AgentRunner tự nạp server_url đã lưu trong agent.db khi không truyền --server
    st2 = LocalStore(dir2 / "agent.db")
    st2.set_kv("server_url", "http://10.213.250.19:8000")
    st2.close()

    runner2 = AgentRunner(data_dir=dir2, dns_port=0, ipc_port=0)
    try:
        assert runner2.net.server_url == "http://10.213.250.19:8000"
    finally:
        runner2.stop()
