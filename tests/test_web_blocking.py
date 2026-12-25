"""Kiểm thử toàn diện cho chặn web (UDP+TCP DNS, TTL clamp, CDN đi kèm, DoH, báo cáo & takeover)."""
import json
from pathlib import Path
import re
import socket
import struct
import subprocess
import threading
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from agent.dns_proxy import (
    DNSProxyServer,
    _recv_exact,
    clamp_dns_ttl,
    collect_blocked_domains,
    decide_domain,
    load_catalog,
)
from agent.screen_time import ScreenTimeTracker
from agent.service import AgentRunner
from agent.start import check_ipc_state, shutdown_ipc_runner
from agent.win_dns import WindowsDNSManager
from app.main import app
from tests.test_win_service import _assert_powershell_balanced

REPO_ROOT = Path(__file__).resolve().parent.parent
WINDOWS_DNS_PS1 = REPO_ROOT / "scripts" / "windows_dns.ps1"


def _build_dns_query(domain: str, qtype: int = 1, txid: int = 0x1234) -> bytes:
    header = struct.pack("!HHHHHH", txid, 0x0100, 1, 0, 0, 0)
    qname = b"".join(bytes([len(p)]) + p.encode("ascii") for p in domain.split(".")) + b"\x00"
    return header + qname + struct.pack("!HH", qtype, 1)


def _build_a_answer(query: bytes, ip_str: str, ttl: int = 3600, tc: bool = False) -> bytes:
    q_end = 12
    while query[q_end] != 0:
        q_end += 1 + query[q_end]
    q_end += 5  # null + qtype + qclass
    flags = 0x8180 | (0x0200 if tc else 0)
    header = query[:2] + struct.pack("!HHHHH", flags, 1, 1, 0, 0)
    answer = struct.pack("!HHHIH", 0xC00C, 1, 1, ttl, 4) + socket.inet_aton(ip_str)
    return header + query[12:q_end] + answer


def _extract_first_answer_ttl(resp: bytes) -> int:
    q_end = 12
    while resp[q_end] != 0:
        q_end += 1 + resp[q_end]
    q_end += 5
    _name, _rtype, _rclass, ttl, _rdlen = struct.unpack("!HHHIH", resp[q_end:q_end + 12])
    return ttl


def _send_udp_dns(host: str, port: int, query: bytes) -> bytes:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(3.0)
        s.sendto(query, (host, port))
        data, _ = s.recvfrom(4096)
        return data


def _send_tcp_dns(host: str, port: int, query: bytes) -> bytes:
    with socket.create_connection((host, port), timeout=3.0) as s:
        s.settimeout(3.0)
        s.sendall(struct.pack("!H", len(query)) + query)
        hdr = _recv_exact(s, 2)
        assert hdr is not None
        length = struct.unpack("!H", hdr)[0]
        body = _recv_exact(s, length)
        assert body is not None
        return body


class _MockUpstreamDNS:
    """Upstream giả lắng nghe cùng cổng trên UDP và TCP để kiểm thử forward, clamp TTL và TC->TCP."""

    def __init__(self, truncate_udp: bool = False, answer_ip: str = "93.184.216.34", ttl: int = 3600):
        self.truncate_udp = truncate_udp
        self.answer_ip = answer_ip
        self.ttl = ttl
        self.tcp_hits = 0
        self.udp_hits = 0
        self._stop = threading.Event()
        self._udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._udp.bind(("127.0.0.1", 0))
        self._udp.settimeout(0.2)
        self.port = self._udp.getsockname()[1]
        self._tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._tcp.bind(("127.0.0.1", self.port))
        self._tcp.listen(8)
        self._tcp.settimeout(0.2)
        self._t_udp = threading.Thread(target=self._serve_udp, daemon=True)
        self._t_tcp = threading.Thread(target=self._serve_tcp, daemon=True)

    def start(self):
        self._t_udp.start()
        self._t_tcp.start()

    def stop(self):
        self._stop.set()
        self._udp.close()
        self._tcp.close()
        self._t_udp.join(timeout=1.5)
        self._t_tcp.join(timeout=1.5)

    def _serve_udp(self):
        while not self._stop.is_set():
            try:
                data, addr = self._udp.recvfrom(4096)
            except OSError:
                continue
            self.udp_hits += 1
            resp = _build_a_answer(data, self.answer_ip, ttl=self.ttl, tc=self.truncate_udp)
            self._udp.sendto(resp, addr)

    def _serve_tcp(self):
        while not self._stop.is_set():
            try:
                conn, _addr = self._tcp.accept()
            except OSError:
                continue
            with conn:
                conn.settimeout(2.0)
                hdr = _recv_exact(conn, 2)
                if not hdr:
                    continue
                msg_len = struct.unpack("!H", hdr)[0]
                data = _recv_exact(conn, msg_len)
                if not data:
                    continue
                self.tcp_hits += 1
                resp = _build_a_answer(data, self.answer_ip, ttl=self.ttl, tc=False)
                conn.sendall(struct.pack("!H", len(resp)) + resp)


def test_dns_proxy_udp_tcp_ttl_clamp_and_tc_fallback():
    upstream = _MockUpstreamDNS(truncate_udp=False, answer_ip="93.184.216.34", ttl=3600)
    upstream.start()
    events = []
    pol = {
        "web": {"inappropriate": "block", "unclassified": "allow"},
        "custom_block": ["tiktok.com"],
        "safesearch": True,
        "exempt": [],
    }
    srv = DNSProxyServer(
        get_policy=lambda: pol,
        on_event=lambda t, s, d: events.append((t, s, d)),
        listen_port=0,
        upstream_host="127.0.0.1",
        upstream_port=upstream.port,
    )
    srv.start()
    try:
        port = srv.bound_port
        # UDP chặn tên miền + CDN đi kèm
        r_blk_udp = _send_udp_dns("127.0.0.1", port, _build_dns_query("v16-webapp.tiktokcdn.com"))
        assert (struct.unpack("!H", r_blk_udp[2:4])[0] & 0x0F) == 3

        # TCP chặn tên miền + SafeSearch (A + AAAA rỗng)
        r_blk_tcp = _send_tcp_dns("127.0.0.1", port, _build_dns_query("www.tiktok.com"))
        assert (struct.unpack("!H", r_blk_tcp[2:4])[0] & 0x0F) == 3

        r_ss_a = _send_tcp_dns("127.0.0.1", port, _build_dns_query("www.google.com", qtype=1))
        flags_a, _qd, an_a = struct.unpack("!HHH", r_ss_a[2:8])
        assert (flags_a & 0x0F) == 0 and an_a == 1
        assert _extract_first_answer_ttl(r_ss_a) <= 30

        r_ss_aaaa = _send_tcp_dns("127.0.0.1", port, _build_dns_query("www.google.com", qtype=28))
        flags_v6, _qd6, an_v6 = struct.unpack("!HHH", r_ss_aaaa[2:8])
        assert (flags_v6 & 0x0F) == 0 and an_v6 == 0

        # Cho phép -> forward upstream và hạ TTL 3600s -> <= 30s
        r_ok_udp = _send_udp_dns("127.0.0.1", port, _build_dns_query("example.com", qtype=1))
        assert (struct.unpack("!H", r_ok_udp[2:4])[0] & 0x0F) == 0
        assert _extract_first_answer_ttl(r_ok_udp) == 30

        r_ok_tcp = _send_tcp_dns("127.0.0.1", port, _build_dns_query("example.org", qtype=1))
        assert (struct.unpack("!H", r_ok_tcp[2:4])[0] & 0x0F) == 0
        assert _extract_first_answer_ttl(r_ok_tcp) == 30

        # Truy vấn ngược/local (.arpa, .local) vẫn forward nhưng không spam on_event
        events.clear()
        _send_udp_dns("127.0.0.1", port, _build_dns_query("1.1.168.192.in-addr.arpa", qtype=12))
        _send_udp_dns("127.0.0.1", port, _build_dns_query("printer.local", qtype=1))
        assert events == []
    finally:
        srv.stop()
        upstream.stop()

    # Kiểm tra UDP response bị TC=1 sẽ tự retry qua TCP upstream
    tc_upstream = _MockUpstreamDNS(truncate_udp=True, answer_ip="1.2.3.4", ttl=7200)
    tc_upstream.start()
    srv2 = DNSProxyServer(
        get_policy=lambda: {"web": {"unclassified": "allow"}, "safesearch": False, "exempt": []},
        listen_port=0,
        upstream_host="127.0.0.1",
        upstream_port=tc_upstream.port,
    )
    srv2.start()
    try:
        resp = _send_udp_dns("127.0.0.1", srv2.bound_port, _build_dns_query("example.com"))
        flags = struct.unpack("!H", resp[2:4])[0]
        assert (flags & 0x0F) == 0 and (flags & 0x0200) == 0
        assert _extract_first_answer_ttl(resp) == 30
        assert tc_upstream.udp_hits >= 1 and tc_upstream.tcp_hits >= 1
    finally:
        srv2.stop()
        tc_upstream.stop()


def test_companion_domains_and_real_inappropriate_catalog():
    cat = load_catalog()
    pol = {
        "web": {"inappropriate": "block", "education": "allow", "entertainment": "allow", "social": "allow"},
        "custom_block": ["youtube.com", "facebook.com", "tiktok.com"],
        "exempt": ["youtube-nocookie.com"],
        "safesearch": True,
    }
    assert decide_domain("rr1---sn.googlevideo.com", pol, cat) == ("block", "parent_block")
    assert decide_domain("i.ytimg.com", pol, cat) == ("block", "parent_block")
    assert decide_domain("scontent.fbcdn.net", pol, cat) == ("block", "parent_block")
    assert decide_domain("v16-webapp.tiktokcdn.com", pol, cat) == ("block", "parent_block")
    assert decide_domain("api.tiktokv.com", pol, cat) == ("block", "parent_block")
    # NT6 và exempt của phụ huynh vẫn luôn ưu tiên cao hơn custom_block
    assert decide_domain("youtube-nocookie.com", pol, cat) == ("allow", "parent_exempt")
    assert decide_domain("111.gov.vn", {**pol, "custom_block": ["111.gov.vn"]}, cat) == ("allow", "nt6_exempt")
    # DoH canary chuẩn của Firefox phải trả NXDOMAIN (F2)
    assert decide_domain("use-application-dns.net", pol, cat) == ("block", "doh_endpoint")
    # Các domain mô phỏng trung tính trong nhóm inappropriate (tuân thủ quy định đề bài)
    assert decide_domain("sub.nsfw-sim-01.example", pol, cat) == ("block", "inappropriate")
    assert decide_domain("gambling-test-01.example", pol, cat) == ("block", "inappropriate")
    # Clamp TTL giữ nguyên packet ngắn/không hợp lệ
    assert clamp_dns_ttl(b"\x00\x01", max_ttl=30) == b"\x00\x01"


def test_catalog_inappropriate_uses_only_safe_example_domains():
    cat = load_catalog()
    bad = [dom for dom, grp in cat.items() if grp == "inappropriate" and not dom.endswith(".example")]
    assert bad == [], f"Nhóm inappropriate chỉ được chứa tên miền mô phỏng .example: {bad}"


def test_windows_dns_manager_upstreams_and_flush(tmp_path):
    backup = tmp_path / "dns_backup.json"
    backup.write_text(
        json.dumps(
            {
                "adapters": [
                    {"InterfaceAlias": "Wi-Fi", "ServerAddresses": ["127.0.0.1", "192.168.1.1", "1.1.1.1", "::1"]},
                    {"InterfaceAlias": "Ethernet", "ServerAddresses": ["192.168.1.1", "8.8.8.8", "0.0.0.0", "fe80::1"]},
                ]
            }
        ),
        encoding="utf-8",
    )
    calls = []

    def fake_runner(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    mgr = WindowsDNSManager(backup_path=backup, runner=fake_runner, platform="win32", register_atexit=False)
    assert mgr.get_saved_upstreams() == [("192.168.1.1", 53), ("1.1.1.1", 53), ("8.8.8.8", 53)]
    assert mgr.flush_cache() is True
    assert calls == [["ipconfig.exe", "/flushdns"]]

    # PowerShell 5.1 ConvertTo-Json xuất "adapters" thành object đơn khi máy chỉ có 1 card mạng
    single_backup = tmp_path / "dns_backup_single.json"
    single_backup.write_text(
        json.dumps({"adapters": {"InterfaceAlias": "Ethernet0", "ServerAddresses": "192.168.100.2"}}),
        encoding="utf-8",
    )
    mgr_single = WindowsDNSManager(backup_path=single_backup, runner=fake_runner, platform="win32", register_atexit=False)
    assert mgr_single.get_saved_upstreams() == [("192.168.100.2", 53)]

    mgr_linux = WindowsDNSManager(backup_path=backup, runner=fake_runner, platform="linux", register_atexit=False)
    assert mgr_linux.flush_cache() is False


def test_policy_sync_flushes_dns_and_events_report_without_422(tmp_path):
    c = TestClient(app)
    c.post("/register", data={"email": "webreport@b.vn", "password": "matkhau-dai-123"}, follow_redirects=False)
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', c.get("/dashboard").text).group(1)
    r = c.post("/children", data={"csrf": t, "name": "Bé Vy", "age": 12}, follow_redirects=True)
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1))
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', r.text).group(1)
    code = re.search(
        r'class="code">([A-Z0-9]{8})',
        c.post(f"/children/{cid}/enroll", data={"csrf": t}, follow_redirects=True).text,
    ).group(1)

    dns_mgr = MagicMock()
    runner = AgentRunner(
        server_url="http://testserver",
        data_dir=tmp_path,
        dns_port=0,
        ipc_port=0,
        manage_dns=True,
        dns_manager=dns_mgr,
    )
    runner.net.client = c
    try:
        runner.net.enroll(code, "fp-webreport")
        # Thêm domain chặn thủ công -> sync_policy_now phải gọi flush_cache
        c.post(f"/children/{cid}/web/domains/add", data={"csrf": t, "list_type": "custom_block", "domain": "tiktok.com"})
        assert runner.sync_policy_now() is True
        dns_mgr.flush_cache.assert_called_once()

        # Phát sinh clock_anomaly (drift_...s) VÀ một event cũ có dấu '=' + blocked_domain
        mono = [100.0]
        wall = [1_700_000_000.0]
        tr = ScreenTimeTracker(monotonic_fn=lambda: mono[0], wall_fn=lambda: wall[0], idle_fn=lambda: 0.0)
        mono[0] += 10.0
        wall[0] -= 300.0
        evs = tr.tick(locked=False, daily_limit_min=120)
        anom_subj = dict(evs)["clock_anomaly"]
        assert "=" not in anom_subj

        runner.store.enqueue_event("ev_legacy_bad", "clock_anomaly", subject="drift=-300s")
        runner.store.enqueue_event("ev_clock_new", "clock_anomaly", subject=anom_subj)
        runner._on_dns_event("blocked_domain", "tiktok.com", "parent_block")
        runner._on_dns_event("domain_query", "khanacademy.org", "education")
        assert runner._urgent_event_flush.is_set() is True

        flushed = runner.net.flush_events()
        assert flushed == 4
        assert runner.store.peek_events(10) == []

        rep_html = c.get(f"/children/{cid}?tab=report").text
        assert "khanacademy.org" in rep_html
        assert "Tên miền bị chặn (7 ngày)" in rep_html
        assert ">1</b>" in rep_html
    finally:
        runner.stop()


def test_ipc_shutdown_enables_admin_takeover(tmp_path):
    runner = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    runner._start_ipc()
    port = runner.bound_ipc_port
    assert check_ipc_state(port, tmp_path) == "running"
    assert shutdown_ipc_runner(port, tmp_path, wait_sec=3.0) is True
    assert check_ipc_state(port, tmp_path) == "down"


def test_windows_dns_ps1_hardened_policies_and_balance():
    content = WINDOWS_DNS_PS1.read_text(encoding="utf-8")
    _assert_powershell_balanced(content, WINDOWS_DNS_PS1.name)
    for token in [
        "BuiltInDnsClientEnabled",
        "QuicAllowed",
        "DisableSmartNameResolution",
        "EnableAutoDoh",
        "Mozilla\\Firefox\\DNSOverHTTPS",
        "CocCoc\\Browser",
        "OGK-Block-DoH-TCP443",
        "OGK-Block-DoH-UDP443",
        "ipconfig.exe /flushdns",
    ]:
        assert token in content, f"Thiếu '{token}' trong windows_dns.ps1"


def test_windows_hosts_sync_and_clear_preserves_existing_entries(tmp_path):
    hosts_file = tmp_path / "hosts"
    hosts_file.write_text("127.0.0.1 localhost\n# user entry\n", encoding="utf-8")
    calls = []

    def fake_runner(cmd, **kw):
        calls.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    mgr = WindowsDNSManager(hosts_path=hosts_file, runner=fake_runner, platform="win32", register_atexit=False)
    pol = {
        "web": {"social": "block", "education": "allow"},
        "custom_block": ["tiktok.com"],
        "exempt": ["zalo.me", "111.gov.vn"],
    }
    blocked = collect_blocked_domains(pol, load_catalog(), runtime_state={"daily_exhausted": False, "fun_blocked": False})
    assert "tiktok.com" in blocked and "tiktokcdn.com" in blocked
    assert "facebook.com" in blocked
    assert "zalo.me" not in blocked and "111.gov.vn" not in blocked

    assert mgr.sync_hosts(blocked) is True
    txt = hosts_file.read_text(encoding="utf-8")
    assert "127.0.0.1 localhost" in txt
    assert "0.0.0.0 tiktok.com" in txt and "0.0.0.0 www.tiktok.com" in txt
    assert ":: facebook.com" in txt

    assert mgr.clear_hosts() is True
    cleaned = hosts_file.read_text(encoding="utf-8")
    assert "127.0.0.1 localhost" in cleaned
    assert "# OGK-BEGIN" not in cleaned
    assert "tiktok.com" not in cleaned
