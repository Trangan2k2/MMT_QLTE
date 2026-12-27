"""Kiểm thử trình khởi chạy tự động 1 lệnh (agent/start.py) & thông báo ghép đôi live."""
import datetime as dt
import json
import re
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import Ev, SessionLocal
from agent.local_store import LocalStore
from agent.net_client import AgentNetClient
from agent.service import AgentRunner
from agent.start import (
    enroll_device,
    is_enrolled,
    is_ipc_running,
    pick_dns_port,
    resolve_data_dir,
    verify_enrollment_online,
)


def _setup_child_and_code(client: TestClient, email: str, child_name: str = "Bé Lan"):
    client.post("/register", data={"email": email, "password": "matkhau-dai-123"}, follow_redirects=False)
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', client.get("/dashboard").text).group(1)
    r = client.post("/children", data={"csrf": t, "name": child_name, "age": 10}, follow_redirects=True)
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1))
    t = re.search(r'name="csrf" value="([0-9a-f]+)"', r.text).group(1)
    enroll_html = client.post(f"/children/{cid}/enroll", data={"csrf": t}, follow_redirects=True).text
    code = re.search(r'class="code">([A-Z0-9]{8})', enroll_html).group(1)
    return cid, code


def test_resolve_data_dir_priority(monkeypatch, tmp_path):
    monkeypatch.delenv("OGK_AGENT_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    # Máy Windows đã cài agent có sẵn ProgramData: thay bằng nơi không ghi được để kết quả không phụ thuộc máy
    (tmp_path / "khong_ghi_duoc").write_text("")
    monkeypatch.setattr("agent.start.DEFAULT_DATA_DIR", tmp_path / "khong_ghi_duoc" / "ogk")
    assert resolve_data_dir() == tmp_path / "agent_data"

    env_dir = tmp_path / "from_env"
    monkeypatch.setenv("OGK_AGENT_DIR", str(env_dir))
    assert resolve_data_dir() == env_dir

    explicit = tmp_path / "explicit"
    assert resolve_data_dir(str(explicit)) == explicit


def test_pick_dns_port_avoids_5353():
    assert pick_dns_port(16000) == 16000
    with patch("agent.start._is_admin", return_value=False):
        chosen = pick_dns_port(None)
    assert chosen != 5353
    assert chosen in (15353, 15354, 15355, 0)


def test_enroll_device_validation_and_persistence(tmp_path):
    c = TestClient(app)
    _cid, code = _setup_child_and_code(c, "launcher1@b.vn", "Bé Dũng")

    def factory(url, store):
        net = AgentNetClient(url, store)
        net.client = c
        return net

    data_dir = tmp_path / "agent_data"
    assert is_enrolled(data_dir) == (False, "")

    # Phải tick đồng ý (NT1)
    ok, msg = enroll_device(data_dir, "http://testserver", code, "Laptop-Dung", agreed=False, client_factory=factory)
    assert not ok and "đồng ý" in msg

    # Địa chỉ server không hợp lệ
    ok, msg = enroll_device(data_dir, "testserver", code, "Laptop-Dung", agreed=True, client_factory=factory)
    assert not ok and "http://" in msg

    # Mã sai -> trả thông báo lỗi tiếng Việt, không crash
    ok, msg = enroll_device(data_dir, "http://testserver", "BADCODE1", "Laptop-Dung", agreed=True, client_factory=factory)
    assert not ok and "không hợp lệ" in msg

    # Mã đúng -> lưu access_token, server_url, child_name
    ok, msg = enroll_device(data_dir, "http://testserver/", code, "Laptop-Dung", agreed=True, client_factory=factory)
    assert ok and "Bé Dũng" in msg

    enrolled, saved_server = is_enrolled(data_dir)
    assert enrolled is True and saved_server == "http://testserver"
    store = LocalStore(data_dir / "agent.db")
    try:
        assert store.get_kv("child_name") == "Bé Dũng"
    finally:
        store.close()


def test_is_ipc_running_detects_active_agent(tmp_path):
    runner = AgentRunner(data_dir=tmp_path, dns_port=0, ipc_port=0)
    runner._start_ipc()
    port = runner.bound_ipc_port
    try:
        assert is_ipc_running(port, tmp_path) is True
    finally:
        runner.stop()
    assert is_ipc_running(port, tmp_path) is False


def test_live_endpoint_reports_new_device_count():
    c = TestClient(app)
    cid, code = _setup_child_and_code(c, "launcher2@b.vn", "Bé Hoa")

    live0 = c.get(f"/children/{cid}/live").json()
    assert live0["device_count"] == 0 and live0["latest_device"] == ""

    r = c.post("/api/device/enroll", json={"code": code, "fingerprint": "fp-hoa", "name": "PC-Cua-Hoa"})
    assert r.status_code == 200

    live1 = c.get(f"/children/{cid}/live").json()
    assert live1["device_count"] == 1 and live1["latest_device"] == "PC-Cua-Hoa"
    assert "seenDevs" in c.get(f"/children/{cid}?tab=profile").text


@pytest.mark.parametrize("has_anomaly", [False, True])
def test_child_page_script_is_valid_js(has_anomaly, tmp_path):
    """Bé chưa có cảnh báo nào: seenAnom từng in ra &#34;&#34; làm hỏng cả script, mất mọi thông báo live."""
    c = TestClient(app)
    cid, code = _setup_child_and_code(c, f"launcher-js-{has_anomaly}@b.vn", "Bé Mai")
    event_id = f"ev-js-{cid}" if has_anomaly else ""
    if has_anomaly:
        with SessionLocal() as db:
            ts = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None).isoformat()
            db.add(Ev(event_id=event_id, ts=ts, device_id=1, child_id=cid, type="clock_anomaly", subject="t", duration_sec=0))
            db.commit()

    html = c.get(f"/children/{cid}?tab=profile&code={code}").text
    script = next(s for s in re.findall(r"<script>(.*?)</script>", html, re.S) if "pollLive" in s)
    values = {n: json.loads(re.search(rf"(?:let|const) {n} = (.*);", script).group(1))
              for n in ("seenReq", "seenAnom", "seenDevs", "activeCode", "currentTab")}
    assert values == {"seenReq": 0, "seenAnom": event_id, "seenDevs": 0, "activeCode": code, "currentTab": "profile"}

    if node := shutil.which("node"):   # có Node thì kiểm tra cú pháp cả đoạn script
        js = tmp_path / "page.js"
        js.write_text(script, encoding="utf-8")
        r = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_enroll_code_cleared_and_live_code_used_after_pairing():
    c = TestClient(app)
    cid, code = _setup_child_and_code(c, "launcher3@b.vn", "Bé Nam")

    # Trước khi ghép đôi: trang profile hiện mã và /live báo code_used = False
    prof_before = c.get(f"/children/{cid}?tab=profile&code={code}").text
    assert f'class="code">{code}' in prof_before
    live_before = c.get(f"/children/{cid}/live?code={code}").json()
    assert live_before["code_used"] is False

    # Ghép đôi thành công
    r = c.post("/api/device/enroll", json={"code": code, "fingerprint": "fp-nam", "name": "Win-Child"})
    assert r.status_code == 200

    # Sau khi ghép đôi: /live báo code_used = True, profile tự ẩn mã đã dùng
    live_after = c.get(f"/children/{cid}/live?code={code}").json()
    assert live_after["code_used"] is True
    assert live_after["device_count"] == 1 and live_after["latest_device"] == "Win-Child"

    prof_after = c.get(f"/children/{cid}?tab=profile&code={code}").text
    assert 'class="code">' not in prof_after
    assert code not in prof_after

    # Trang Tổng quan hiện thông báo kết nối thành công kèm tên máy
    overview = c.get(f"/children/{cid}?tab=overview&paired=Win-Child")
    assert overview.status_code == 200
    assert "Kết nối thành công!" in overview.text and "Win-Child" in overview.text


def test_remote_lock_unlock_alerts_status_and_os_lock(tmp_path):
    import httpx

    os_locked = []
    runner = AgentRunner(
        data_dir=tmp_path,
        dns_port=0,
        ipc_port=0,
        os_lock=True,
        os_lock_fn=lambda: os_locked.append(True),
    )
    runner._start_ipc()
    base = f"http://127.0.0.1:{runner.bound_ipc_port}"
    hdr = {"X-IPC-Token": runner.ipc_token}
    try:
        runner._apply_command({"cmd_id": 501, "type": "lock"})
        assert runner.locked is True
        assert os_locked == [True]
        with httpx.Client(trust_env=False, timeout=2.0) as cli:
            st = cli.get(f"{base}/status", headers=hdr).json()
            assert st["locked"] is True and st["lock_reason"] == "parent"
            assert any(a["kind"] == "locked" and a["subject"] == "parent_lock" for a in st["alerts"])

            runner._apply_command({"cmd_id": 502, "type": "unlock"})
            assert runner.locked is False
            st2 = cli.get(f"{base}/status", headers=hdr).json()
            assert st2["locked"] is False and st2["lock_reason"] == ""
    finally:
        runner.stop()


def test_lock_screen_copy_and_ws_header_kwarg():
    from agent.service import _ws_header_kwarg
    from agent.tray_ui import format_alert_message, format_lock_screen_copy

    assert "Phụ huynh đã tạm khóa" in format_alert_message({"kind": "locked", "subject": "parent_lock"})
    assert "hết thời gian" in format_alert_message({"kind": "locked", "subject": "daily_limit"})

    t_p, d_p = format_lock_screen_copy("parent", 30, 120)
    assert "TẠM KHÓA" in t_p and "Mở khóa" in d_p
    t_q, d_q = format_lock_screen_copy("quota", 120, 120)
    assert "HẾT THỜI GIAN" in t_q and "120 / 120" in d_q

    def _new_ws(uri, *, additional_headers=None):
        return None

    def _old_ws(uri, *, extra_headers=None):
        return None

    assert _ws_header_kwarg(_new_ws) == "additional_headers"
    assert _ws_header_kwarg(_old_ws) == "extra_headers"


def test_copied_or_legacy_agent_db_clears_and_prompts_reenroll(tmp_path):
    # Trường hợp 1: agent.db cũ không có machine_fp (ví dụ đóng gói sẵn trong file zip)
    legacy_dir = tmp_path / "legacy"
    st = LocalStore(legacy_dir / "agent.db")
    st.set_kv("access_token", "stale-tok")
    st.set_kv("server_url", "http://192.168.1.10:8000")
    st.save_policy(1, {"daily_limit_min": 60}, "sig")
    st.close()

    enrolled, saved_srv = is_enrolled(legacy_dir)
    assert enrolled is False and saved_srv == "http://192.168.1.10:8000"
    st_after = LocalStore(legacy_dir / "agent.db")
    try:
        assert st_after.get_kv("access_token") == ""
        assert st_after.load_policy() == (None, None, None)
    finally:
        st_after.close()

    # Trường hợp 2: agent.db đã ghép đôi trên máy khác (machine_fp không khớp)
    c = TestClient(app)
    _cid, code = _setup_child_and_code(c, "mfp@b.vn", "Bé An")

    def factory(url, store):
        net = AgentNetClient(url, store)
        net.client = c
        return net

    copied_dir = tmp_path / "copied"
    ok, _msg = enroll_device(copied_dir, "http://testserver", code, "May-Cu", agreed=True, client_factory=factory)
    assert ok is True
    assert is_enrolled(copied_dir)[0] is True

    enrolled_other, srv_other = is_enrolled(copied_dir, expected_machine_fp="win32-other-pc-000000000000")
    assert enrolled_other is False and srv_other == "http://testserver"
    st_copied = LocalStore(copied_dir / "agent.db")
    try:
        assert st_copied.get_kv("access_token") == ""
        assert st_copied.get_kv("machine_fp") == ""
    finally:
        st_copied.close()


def test_verify_enrollment_online_revoked_vs_offline(tmp_path):
    import httpx

    c = TestClient(app)
    cid, code = _setup_child_and_code(c, "verify@b.vn", "Bé Bảo")
    csrf_tok = re.search(r'name="csrf" value="([0-9a-f]+)"', c.get(f"/children/{cid}?tab=remote").text).group(1)

    def factory(url, store):
        net = AgentNetClient(url, store)
        net.client = c
        return net

    data_dir = tmp_path / "dev"
    ok, _msg = enroll_device(data_dir, "http://testserver", code, "Laptop-Bao", agreed=True, client_factory=factory)
    assert ok is True
    assert verify_enrollment_online(data_dir, "http://testserver", client_factory=factory) is True

    # Offline -> giữ nguyên phiên ghép đôi và policy_cache
    def offline_factory(url, store):
        net = AgentNetClient(url, store)

        def _boom(*_a, **_kw):
            raise httpx.ConnectError("network down")

        net.client.request = _boom
        return net

    assert verify_enrollment_online(data_dir, "http://testserver", client_factory=offline_factory) is True
    assert is_enrolled(data_dir)[0] is True

    # Thu hồi thiết bị trên Server -> tự xóa phiên để yêu cầu ghép đôi lại
    st = LocalStore(data_dir / "agent.db")
    did = st.get_kv("device_id")
    st.close()
    c.post(f"/children/{cid}/devices/{did}/revoke", data={"csrf": csrf_tok})
    assert verify_enrollment_online(data_dir, "http://testserver", client_factory=factory) is False
    assert is_enrolled(data_dir)[0] is False


def test_child_page_uses_theme_colors_only():
    """Màu ghi cứng không đổi theo giao diện tối: thông báo ghép đôi từng là chữ sáng trên nền sáng."""
    html = (Path(__file__).resolve().parent.parent / "app/templates/child.html").read_text(encoding="utf-8")
    assert re.findall(r"#[0-9a-fA-F]{6}\b", html) == []
