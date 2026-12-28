"""Ngắt kết nối cũ của trình duyệt khi trang vừa bị chặn (hết tạm nghỉ, đổi luật, khóa máy)."""
import ctypes
import socket
import struct
import sys
from collections import namedtuple

import psutil
import pytest

from agent import service as agent_service
from agent import win_conn
from agent.dns_proxy import DNSProxyServer, answer_ips, build_a_response
from agent.service import AgentRunner

CHESS, WIKI, SCHOOL = "104.17.1.1", "198.35.26.96", "203.0.113.7"
L = ("192.168.1.5", 50000)


def _query(domain):
    q = b"\x12\x34\x01\x00" + struct.pack("!HHHH", 1, 0, 0, 0)
    return q + b"".join(bytes([len(p)]) + p.encode() for p in domain.split(".")) + b"\0" + struct.pack("!HH", 1, 1)


def _proxy(policy, table, state=None, **kw):
    p = DNSProxyServer(get_policy=lambda: policy, get_runtime_state=lambda: state or {}, **kw)

    def upstream(pkt):
        name = ".".join(_labels(pkt))
        return build_a_response(pkt, len(pkt), table[name]) if name in table else None
    p._forward_upstream = upstream
    return p


def _labels(pkt):
    i = 12
    while pkt[i]:
        yield pkt[i + 1:i + 1 + pkt[i]].decode()
        i += 1 + pkt[i]


def test_answer_ips_reads_a_records_and_survives_garbage():
    q = _query("chess.com")
    resp = build_a_response(q, len(q), CHESS)
    assert answer_ips(resp) == [CHESS]
    for n in range(len(resp)):
        answer_ips(resp[:n])   # gói cụt không được ném lỗi


def test_verdict_after_pause_only_hits_blocked_site():
    state = {"paused": True}
    p = _proxy({"web": {"games": "block"}}, {"www.chess.com": CHESS, "wikipedia.org": WIKI}, state)
    p.handle_packet(_query("www.chess.com"))
    p.handle_packet(_query("wikipedia.org"))
    assert p.ip_verdict(CHESS) == "allow"      # đang tạm nghỉ
    state["paused"] = False
    assert p.ip_verdict(CHESS) == "block"
    assert p.ip_verdict(WIKI) == "allow"
    assert p.ip_verdict("9.9.9.9") == "allow"  # IP lạ: không đụng tới


def test_shared_ip_emergency_sites_and_ogk_server_are_protected():
    table = {"chess.com": CHESS, "wikipedia.org": CHESS, "lichess.org": SCHOOL, "truong.edu.vn": SCHOOL, "ogk.test": WIKI}
    state = {"paused": True}
    p = _proxy({"web": {"games": "block"}}, table, state, always_allow_hosts={"ogk.test", "100.65.1.1"})
    for d in table:
        p.handle_packet(_query(d))
    state.update(paused=False)
    assert p.ip_verdict(CHESS) == "shared"
    assert p.ip_verdict(SCHOOL) == "allow"     # chung IP với trang trường học (NT6)
    state["locked"] = True
    assert p.ip_verdict(WIKI) == "allow"
    assert p.ip_verdict("100.65.1.1") == "allow"


def test_resolved_map_is_bounded_and_can_be_cleared(monkeypatch):
    monkeypatch.setattr("agent.dns_proxy.MAX_RESOLVED_IPS", 3)
    table = {f"a{i}.com": f"10.0.0.{i}" for i in range(6)}
    p = _proxy({}, table)
    for d in table:
        p.handle_packet(_query(d))
    assert list(p._resolved) == ["10.0.0.3", "10.0.0.4", "10.0.0.5"]
    p.forget_resolved()
    assert not p._resolved


def _runner(tmp_path, conns, policy):
    closed = []

    def cut(should_cut):
        def close(_l, r):
            closed.append(r[0])
            return 0
        return win_conn.cut_connections(should_cut, connections=conns, close_fn=close)
    r = AgentRunner(server_url="http://testserver", data_dir=tmp_path, dns_port=0, ipc_port=0, cut_connections_fn=cut)
    r.manage_dns = True
    r.policy = policy
    r._flush_os_dns_cache = lambda: None
    return r, closed


def test_end_of_pause_cuts_repeatedly_then_stops(tmp_path, monkeypatch):
    clock = [1000.0]
    r, closed = _runner(tmp_path, [(L, (CHESS, 443)), (L, (WIKI, 443))], {"web": {"games": "block"}})
    r.dns._resolved.update({CHESS: {"chess.com"}, WIKI: {"wikipedia.org"}})
    monkeypatch.setattr(agent_service.time, "monotonic", lambda: clock[0])
    r._start_pause(120)
    r._cut_stale_connections()
    assert closed == []
    r._end_pause()
    r._cut_stale_connections()
    clock[0] += 60
    r._cut_stale_connections()     # trình duyệt nối lại bằng IP còn nhớ
    assert closed == [CHESS, CHESS]
    clock[0] += 60
    r._cut_stale_connections()     # hết cửa sổ 90 giây
    assert closed == [CHESS, CHESS]


def test_shared_ip_is_cut_once_and_policy_change_triggers(tmp_path):
    r, closed = _runner(tmp_path, [(L, (CHESS, 443))], {"web": {}})
    r.dns._resolved[CHESS] = {"chess.com", "wikipedia.org"}
    r._cut_stale_connections()
    assert closed == []
    r.policy = {"web": {}, "custom_block": ["chess.com"]}
    for _ in range(3):
        r._cut_stale_connections()
    assert closed == [CHESS]


def test_error_does_not_break_the_loop(tmp_path):
    r, _ = _runner(tmp_path, [], {"web": {}})

    def boom(_):
        raise psutil.AccessDenied()
    r._cut_connections = boom
    r._cut_stale_connections()


def test_does_nothing_when_agent_does_not_manage_dns(tmp_path):
    r, closed = _runner(tmp_path, [(L, (CHESS, 443))], {"web": {"games": "block"}})
    r.manage_dns = False
    r.dns._resolved[CHESS] = {"chess.com"}
    r._cut_stale_connections()
    assert closed == []


def test_cut_counts_failures_and_ipv6():
    conns = [(L, (CHESS, 443)), (L, (WIKI, 443)), (("::1", 1), ("2606:4700::1", 443))]
    res = win_conn.cut_connections(lambda ip: True, conns, close_fn=lambda _l, r: 0 if r[0] == CHESS else 5)
    assert res == (1, 1, 1)


def test_only_browser_processes_are_listed(monkeypatch):
    A = namedtuple("A", "ip port")

    class C:
        def __init__(self, pid, status=psutil.CONN_ESTABLISHED):
            self.pid, self.status, self.laddr, self.raddr = pid, status, A(*L), A(CHESS, 443)
    names = {1: "chrome.exe", 2: "tailscaled.exe"}
    monkeypatch.setattr(win_conn.psutil, "net_connections", lambda kind: [C(1), C(2), C(None), C(1, "TIME_WAIT")])
    monkeypatch.setattr(win_conn.psutil, "Process", lambda pid: type("P", (), {"name": lambda self: names[pid]})())
    assert win_conn.browser_connections() == [(L, (CHESS, 443))]


def test_tcp_row_layout():
    raw = bytes(win_conn.build_tcp_row(("192.168.1.5", 50000), ("1.2.3.4", 443)))
    assert len(raw) == 20 and struct.unpack("=I", raw[:4])[0] == 12
    assert raw[4:8] == bytes([192, 168, 1, 5]) and raw[8:10] == struct.pack("!H", 50000)
    assert raw[12:16] == bytes([1, 2, 3, 4]) and raw[16:18] == struct.pack("!H", 443)


@pytest.mark.skipif(sys.platform != "win32" or not ctypes.windll.shell32.IsUserAnAdmin(),
                    reason="cần Windows và quyền Administrator")
def test_real_windows_connection_is_closed():
    with socket.create_server(("127.0.0.1", 0)) as srv, socket.create_connection(srv.getsockname()) as cli:
        conn, _ = srv.accept()
        with conn:
            assert win_conn.close_tcp4(cli.getsockname(), cli.getpeername()) == 0
            cli.settimeout(3)
            with pytest.raises(ConnectionError):
                cli.sendall(b"x")
                if cli.recv(1) == b"":
                    raise ConnectionResetError
