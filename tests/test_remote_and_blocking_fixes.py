"""Hồi quy cho các lỗi chặn web và cho việc mở Server ra Internet."""
import re
import socket
import threading
import time
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app.main as m
from agent.config import second_level_domain
from agent.dns_proxy import DNSProxyServer, collect_blocked_domains, decide_domain, load_catalog
from agent.net_client import AgentNetClient
from agent.local_store import LocalStore
from agent.screen_time import ScreenTimeTracker
from agent.service import AgentRunner, _is_ws_auth_error
from tests.test_docker_config import _fake_request
from tests.test_web_blocking import _build_dns_query, _MockUpstreamDNS

LIMITED = {"daily_exhausted": True, "fun_blocked": True}
rcode = lambda resp: resp[3] & 0x0F


def test_exempt_site_opens_its_cdn_but_explicit_block_wins():
    cat = load_catalog()
    pol = {"web": {"entertainment": "limit"}, "exempt": ["youtube.com"], "custom_block": []}
    assert decide_domain("rr1.googlevideo.com", pol, cat, LIMITED)[0] == "allow"
    assert "googlevideo.com" not in collect_blocked_domains(pol, cat, LIMITED)
    pol["custom_block"] = ["googlevideo.com"]
    assert decide_domain("rr1.googlevideo.com", pol, cat) == ("block", "parent_block")
    assert "googlevideo.com" in collect_blocked_domains(pol, cat)


def test_custom_block_with_www_blocks_whole_site():
    pol = {"custom_block": ["www.tiktok.com"]}
    for d in ("tiktok.com", "m.tiktok.com", "v16.tiktokcdn.com"):
        assert decide_domain(d, pol, {})[0] == "block"


def test_server_host_resolves_while_locked_and_is_not_reported():
    up = _MockUpstreamDNS(); up.start()
    events = []
    srv = DNSProxyServer(
        get_policy=lambda: {}, catalog={}, get_runtime_state=lambda: {"locked": True},
        on_event=lambda *a: events.append(a), upstream_host="127.0.0.1", upstream_port=up.port,
        always_allow_hosts={"nha.tail1.ts.net"},
    )
    try:
        assert rcode(srv.handle_packet(_build_dns_query("nha.tail1.ts.net"))) == 0
        assert events == []
        assert rcode(srv.handle_packet(_build_dns_query("khac.tail1.ts.net"))) == 3
    finally:
        up.stop()


def test_dead_upstream_gives_servfail_and_is_deprioritised():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:   # cổng có nghe nhưng không bao giờ trả lời
        s.bind(("127.0.0.1", 0)); dead = s.getsockname()
        srv = DNSProxyServer(get_policy=lambda: {}, catalog={}, upstream_host=dead[0], upstream_port=dead[1])
        assert rcode(srv.handle_packet(_build_dns_query("example.com"))) == 2
        up = _MockUpstreamDNS(); up.start()
        try:
            srv.set_upstream_servers([dead, ("127.0.0.1", up.port)])
            t = time.monotonic()
            assert rcode(srv.handle_packet(_build_dns_query("example.com"))) == 0
            assert time.monotonic() - t < 0.5
        finally:
            up.stop()


def test_quota_lock_emitted_once():
    clock = [0.0]
    tr = ScreenTimeTracker(monotonic_fn=lambda: clock[0], wall_fn=lambda: 1_700_000_000 + clock[0],
                           idle_fn=lambda: 0.0, initial_used_sec=600)
    locked, count = False, 0
    for _ in range(100):
        clock[0] += 2
        if any(e[0] == "locked" for e in tr.tick(locked, 5)):
            locked, count = True, count + 1
    assert count == 1


def test_hosts_only_used_when_system_dns_unavailable(tmp_path):
    mgr = MagicMock(); mgr.network_snapshot.return_value = (frozenset({"g1"}), frozenset({"Ethernet"}))
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0, manage_dns=True, dns_manager=mgr)
    try:
        r._apply_system_dns()
        mgr.clear_hosts.assert_called(); mgr.sync_hosts.assert_not_called()
        r._reapply_dns_if_network_changed(); r._reapply_dns_if_network_changed()
        assert mgr.enable.call_count == 2   # lần đầu + đúng 1 lần cho card mạng mới
        mgr.enable.side_effect = RuntimeError("Access denied")
        r._apply_system_dns()
        mgr.sync_hosts.assert_called_once()
        r._dns_runtime_state = lambda: {"daily_exhausted": True, "fun_blocked": False}
        r._refresh_hosts_if_limit_changed(); r._refresh_hosts_if_limit_changed()
        assert mgr.sync_hosts.call_count == 2
    finally:
        r.stop()


def test_schedule_lock_reason_survives_restart(tmp_path):
    r = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    r.locked = r._locked_by_schedule = True
    r.stop()
    r2 = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    try:
        assert r2._locked_by_schedule is True
        assert r2.enforce_schedule_lock() is False   # chưa có lịch cấm -> tự mở
    finally:
        r2.stop()


def _csrf(html): return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)


def _family(email):
    c = TestClient(m.app)
    c.post("/register", data={"email": email, "password": "matkhau-dai-123"})
    r = c.post("/children", data={"csrf": _csrf(c.get("/dashboard").text), "name": "An", "age": 12})
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1)); t = _csrf(r.text)
    html = c.post(f"/children/{cid}/enroll", data={"csrf": t}).text
    return c, cid, t, re.search(r'class="code">([A-Z0-9]{8})', html).group(1), html


def test_token_rotation_concurrent_and_lost_response(tmp_path):
    c, _cid, _t, code, _ = _family("refresh@b.vn")
    st = LocalStore(tmp_path / "a.db"); net = AgentNetClient("http://testserver", st); net.client = c
    net.enroll(code, "fp")
    old_tok, old_r = st.get_kv("access_token"), st.get_kv("refresh_token")
    res = []
    ts = [threading.Thread(target=lambda: res.append(net.refresh_access_token(stale_token=old_tok))) for _ in range(5)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert res == [True] * 5 and net.auth_revoked is False
    # Server đã xoay nhưng máy bé không nhận được phản hồi: refresh token cũ dùng lại được đúng 1 lần
    st.set_kv("refresh_token", old_r)
    assert net.refresh_access_token() is True
    assert c.post("/api/device/refresh", json={"refresh_token": old_r}).status_code == 401
    st.close()


def test_html_200_from_captive_portal_does_not_crash_agent(tmp_path):
    st = LocalStore(tmp_path / "a.db"); net = AgentNetClient("http://testserver", st)
    resp = MagicMock(status_code=200); resp.json.side_effect = ValueError("not json")
    net.client = MagicMock(); net.client.request.return_value = resp; net.client.post.return_value = resp
    st.set_kv("refresh_token", "x" * 20); st.enqueue_event("ev_000001", "locked")
    assert net.heartbeat(1, 0, "ALLOWED", []) is None
    assert net.flush_events() == 0 and net.refresh_access_token() is False
    st.close()


def test_ws_auth_error_detection():
    class Handshake(Exception): response = MagicMock(status_code=403)
    assert _is_ws_auth_error(Handshake()) and not _is_ws_auth_error(OSError("mất mạng"))


def test_old_ws_close_keeps_new_connection():
    c, _cid, _t, code, _ = _family("ws-reconnect@b.vn")
    d = c.post("/api/device/enroll", json={"code": code, "fingerprint": "fp"}).json()
    h = {"Authorization": "Bearer " + d["token"]}
    with c.websocket_connect("/ws/device", headers=h):
        with c.websocket_connect("/ws/device", headers=h):
            new = m.live[d["device_id"]]
            m.live[d["device_id"]] = marker = MagicMock()
        assert new is not marker and m.live[d["device_id"]] is marker   # socket khác đóng không xóa socket đang sống
        m.live.pop(d["device_id"])


def test_spoofed_xff_cannot_dodge_rate_limit(monkeypatch):
    monkeypatch.setenv("OGK_SECURE", "1")
    assert m.ip(_fake_request("127.0.0.1", "1.2.3.4, 203.0.113.9")) == "203.0.113.9"
    assert m.ip(_fake_request("127.0.0.1", "192.168.1.7")) == "192.168.1.7"


def test_registration_can_be_closed(monkeypatch):
    monkeypatch.setenv("OGK_REGISTER", "closed")
    c = TestClient(m.app)
    assert 'action="/register"' not in c.get("/login").text
    assert c.post("/register", data={"email": "la@b.vn", "password": "matkhau-dai-123"}).status_code == 403


def test_clean_domain():
    assert m.clean_domain("https://www.TikTok.com/@abc?x=1") == "tiktok.com"
    assert m.clean_domain("edu.vn") == "edu.vn"
    for bad in ("com.vn", "co.uk", "com", "khong hop le", "http://[", ""):
        with pytest.raises(HTTPException):
            m.clean_domain(bad)
    assert second_level_domain("news.bbc.co.uk") == "bbc.co.uk"


def test_approving_unblock_removes_manual_block_and_page_shows_server_url(monkeypatch):
    monkeypatch.setenv("OGK_PUBLIC_URL", "https://nha.example.com/")
    c, cid, t, code, html = _family("duyet@b.vn")
    assert "<b>https://nha.example.com</b>" in c.get(f"/children/{cid}?tab=profile").text
    h = {"Authorization": "Bearer " + c.post("/api/device/enroll", json={"code": code, "fingerprint": "fp"}).json()["token"]}
    c.post(f"/children/{cid}/web/domains/add", data={"csrf": t, "list_type": "custom_block", "domain": "https://tiktok.com/"})
    assert c.post("/api/device/requests", headers=h, json={"kind": "unblock_domain", "subject": "com.vn"}).status_code == 422
    rid = c.post("/api/device/requests", headers=h, json={"kind": "unblock_domain", "subject": "www.tiktok.com"}).json()["request_id"]
    c.post(f"/requests/{rid}/answer", data={"csrf": t, "decision": "approve"})
    pol = c.get("/api/device/policy", headers=h).json()["policy"]
    assert "tiktok.com" in pol["exempt"] and pol["custom_block"] == []
