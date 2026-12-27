"""Máy đang khóa mà bị thu hồi: ghép đôi lại từ màn hình khóa, và không dùng được để thoát khóa."""
import datetime as dt
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from agent.service import AgentRunner
from app.main import app


def _csrf(html):
    return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)


def _new_code(c, cid):
    html = c.post(f"/children/{cid}/enroll", data={"csrf": _csrf(c.get(f"/children/{cid}").text)}).text
    return re.search(r'class="code">([A-Z0-9]{8})', html).group(1)


@pytest.fixture
def locked(tmp_path, request):
    c = TestClient(app)
    c.post("/register", data={"email": f"re-{abs(hash(request.node.name))}@b.vn", "password": "matkhau-dai-123"})
    r = c.post("/children", data={"csrf": _csrf(c.get("/dashboard").text), "name": "Bé Tí", "age": 10})
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1))
    runner = AgentRunner(server_url="http://testserver", data_dir=tmp_path, dns_port=0, ipc_port=0)
    runner.net.client = c
    dev = runner.net.enroll(_new_code(c, cid), fingerprint="f")
    assert runner.sync_policy_now()
    # Trưa thứ Tư, luôn trong khung giờ mặc định
    runner.tracker.now_local = lambda: dt.datetime(2026, 12, 23, 12, 0, tzinfo=dt.timezone(dt.timedelta(hours=7)))
    runner._apply_command({"type": "lock", "cmd_id": 1})
    runner.tracker.used_today_sec = 7200.0
    runner._start_ipc()

    def post(code):
        with httpx.Client(trust_env=False, timeout=5.0) as cli:
            return cli.post(f"http://127.0.0.1:{runner.bound_ipc_port}/re-enroll",
                            headers={"X-IPC-Token": runner.ipc_token}, json={"code": code})

    def revoke():
        c.post(f"/children/{cid}/devices/{dev['device_id']}/revoke", data={"csrf": _csrf(c.get(f"/children/{cid}").text)})
        assert runner.net.heartbeat(1, 0, "LOCKED", []) is None
        assert runner.net.auth_revoked is True

    yield c, cid, runner, post, revoke
    runner.stop()


def test_valid_code_unlocks_and_forgets_old_child(locked):
    c, cid, runner, post, revoke = locked
    revoke()
    assert runner.store.peek_events(10) or runner.store.enqueue_event("cu", "locked") is None
    runner.policy = {**runner.policy, "version": 99}
    r = post(_new_code(c, cid).lower())
    assert r.status_code == 200, r.text
    assert runner.locked is False and runner.net.auth_revoked is False
    assert runner.tracker.used_today_sec == 0.0 and runner.store.peek_events(10) == []
    assert runner.policy["version"] == 1   # chính sách của hồ sơ mới, dù số phiên bản nhỏ hơn
    assert runner.net.heartbeat(1, 0, "ALLOWED", []) is not None
    runner._apply_command({"type": "lock", "cmd_id": 1})   # máy chủ đếm lại mã lệnh từ 1
    assert runner.locked is True


def test_wrong_code_keeps_lock_even_after_restart(locked):
    _c, _cid, runner, post, revoke = locked
    revoke()
    r = post("SAIMA234")
    assert r.status_code == 400 and "không hợp lệ" in r.json()["error"]
    assert runner.locked is True and runner.tracker.used_today_sec == 7200.0
    assert runner.store.load_daily_state(runner.tracker.current_day.isoformat())["locked"] is True
    assert runner.store.load_policy()[0] is not None


def test_paired_device_cannot_switch_account_to_escape_lock(locked):
    c, cid, runner, post, _revoke = locked
    token = runner.store.get_kv("access_token")
    assert post(_new_code(c, cid)).status_code == 400
    assert runner.locked is True and runner.store.get_kv("access_token") == token


def test_still_locked_when_new_policy_is_outside_schedule(locked):
    c, cid, runner, post, revoke = locked
    revoke()
    runner.apps.slot_allowed = lambda *_a: False
    assert post(_new_code(c, cid)).status_code == 200
    assert runner.locked is True and runner._locked_by_schedule is True


@pytest.mark.parametrize("reason", ["parent", "schedule"])
def test_approved_unlock_request_opens_machine(locked, reason):
    c, cid, runner, _post, _revoke = locked
    runner._applied_cmd_ids.clear()   # mã lệnh 1 trong fixture là giả
    runner.tracker.used_today_sec = 0.0
    if reason == "schedule":
        runner.locked = False
        runner.apps.slot_allowed = lambda *_a: False
        assert runner.enforce_schedule_lock() is True
    res, err = runner.net.send_request_with_error("unlock", "Nộp bài", subject=reason)
    assert res, err
    label = c.get(f"/children/{cid}/live").json()["latest_request"]["label"]
    page = c.get(f"/children/{cid}?tab=requests").text
    assert label.startswith("Xin mở khóa máy") and label in page and ("30 phút" in label) == (reason == "schedule")

    c.post(f"/requests/{res['request_id']}/answer", data={"csrf": _csrf(page), "decision": "approve"})
    cmds = runner.net.heartbeat(1, 0, "LOCKED", [])["commands"]
    assert [x["type"] for x in cmds] == ["unlock"]
    runner._apply_command(cmds[0])
    assert runner.locked is False and runner.extra_min == 0
    assert runner.enforce_schedule_lock() is False   # không bị khóa lại ngay ở vòng lặp kế tiếp


def test_denied_unlock_request_keeps_lock(locked):
    c, cid, runner, _post, _revoke = locked
    res, _err = runner.net.send_request_with_error("unlock", "Chơi", subject="parent")
    page = c.get(f"/children/{cid}?tab=requests").text
    c.post(f"/requests/{res['request_id']}/answer", data={"csrf": _csrf(page), "decision": "deny"})
    assert runner.net.heartbeat(1, 0, "LOCKED", [])["commands"] == [] and runner.locked is True
