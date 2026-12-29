"""Chế độ chỉ cho phép ứng dụng, giá trị cũ và mới trong nhật ký, token của trang /kid, hình minh họa cho trẻ."""
import datetime as dt
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

import app.main as m
from agent.app_controller import AppController, is_protected_process
from agent.tray_ui import explain_block_reason, report_picture
from tests.test_flow import csrf, setup

KID = r"LAPTOP\be"


def _proc(name, exe, user=KID):
    p = {"name": name, "exe": exe, "username": user, "killed": 0}
    p["terminate"] = lambda: p.__setitem__("killed", p["killed"] + 1)
    return p


def _policy(mode, apps=()):
    return {"app_mode": mode, "apps": list(apps), "groups": {}}


CHROME = {"name": "Chrome", "exe": "chrome.exe", "sha256": "", "group": "study", "enabled": True}


def test_allowlist_closes_only_unlisted_user_apps():
    procs = [
        _proc("game.exe", r"C:\Users\be\Downloads\game.exe"),
        _proc("chrome.exe", r"C:\Program Files\Google\Chrome\chrome.exe"),
        _proc("explorer.exe", r"C:\Windows\explorer.exe"),
        _proc("driver.exe", r"C:\Program Files\Hang\driver.exe", r"NT AUTHORITY\SYSTEM"),
        _proc("la.exe", r"D:\la.exe", None),          # không đọc được chủ tiến trình
        _proc("an.exe", ""),                           # không đọc được đường dẫn
    ]
    blocked = AppController().enforce_once(_policy("allowlist", [CHROME]), False, 0, processes=procs)
    assert blocked == [("game.exe", "not_allowed")]
    assert [p["killed"] for p in procs] == [1, 0, 0, 0, 0, 0]


@pytest.mark.parametrize("policy", [_policy("blocklist", [CHROME]), {"apps": [CHROME], "groups": {}}])
def test_blocklist_and_old_policies_keep_unlisted_apps(policy):
    p = _proc("game.exe", r"C:\Users\be\game.exe")
    assert AppController().enforce_once(policy, False, 0, processes=[p]) == [] and p["killed"] == 0


def test_protected_paths(monkeypatch):
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    own = (r"C:\OGK\.venv", r"C:\Python314")
    prot = lambda path, user=KID: is_protected_process(path, user, own)
    assert prot(r"C:\WINDOWS\System32\sihost.exe") and prot(r"C:\Python314\pythonw.exe") and prot(r"c:\ogk\.venv\Scripts\python.exe")
    assert prot(r"C:\Program Files (x86)\Microsoft\EdgeWebView\Application\1\msedgewebview2.exe")
    assert not prot(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    assert not prot(r"C:\Windows\Temp\game.exe")       # thư mục tài khoản thường ghi được
    assert not prot(r"C:\WindowsGame\game.exe") and not prot(r"C:\Python314x\a.exe")


def test_allowlist_reports_respawning_app_once_per_minute():
    clock = [0.0]; seen = []
    c = AppController(monotonic_fn=lambda: clock[0])
    for t in (0, 2, 4, 61):
        clock[0] = t
        p = _proc("Riot Client.exe", r"D:\Riot Client.exe")
        c.enforce_once(_policy("allowlist"), False, 0, processes=[p], on_block=lambda a, r: seen.append((a["exe"], r)))
        assert p["killed"] == 1                         # vẫn đóng ở mọi lượt quét
    assert seen == [("Riot_Client.exe", "not_allowed")] * 2
    assert c.match_app(_policy("allowlist", [{**CHROME, "exe": "Riot_Client.exe"}]), "Riot Client.exe", "")
    assert "chỉ cho phép" in explain_block_reason("blocked_app", "not_allowed")


def _enroll(p, cid, t):
    loc = p.post(f"/children/{cid}/enroll", data={"csrf": t}, follow_redirects=False).headers["location"]
    code = loc.split("code=")[1]
    j = TestClient(m.app).post("/api/device/enroll", json={"code": code, "fingerprint": "fp-" + code, "name": "Máy An"}).json()
    return {"Authorization": "Bearer " + j["token"]}, j["device_id"]


def test_mode_toggle_and_approving_unlisted_app():
    p = TestClient(m.app); cid, t = setup(p, "mode@b.vn"); h, _ = _enroll(p, cid, t); a = TestClient(m.app)
    assert p.post(f"/children/{cid}/apps/mode", data={"mode": "allowlist"}).status_code == 403   # thiếu CSRF
    assert p.post(f"/children/{cid}/apps/mode", data={"csrf": t, "mode": "bậy"}).status_code == 422
    p.post(f"/children/{cid}/apps/mode", data={"csrf": t, "mode": "allowlist"})
    assert a.get("/api/device/policy", headers=h).json()["policy"]["app_mode"] == "allowlist"
    rid = a.post("/api/device/requests", headers=h, json={"kind": "open_app", "subject": "scratch.exe", "reason": "học"}).json()["request_id"]
    p.post(f"/requests/{rid}/answer", data={"csrf": t, "decision": "approve"})
    apps = a.get("/api/device/policy", headers=h).json()["policy"]["apps"]
    assert any(x["exe"] == "scratch.exe" and x["enabled"] for x in apps)
    text = " | ".join(c for i in a.get("/api/device/me/audit", headers=h).json() for c in i["changed"])
    assert "chặn theo danh sách → chỉ cho phép ứng dụng trong danh sách" in text and "Thêm ứng dụng scratch.exe" in text


def test_audit_has_old_and_new_values():
    p = TestClient(m.app); cid, t = setup(p, "audit@b.vn"); h, did = _enroll(p, cid, t); a = TestClient(m.app)
    post = lambda path, **d: p.post(f"/children/{cid}/{path}", data={"csrf": t, **d})
    post("command", type="add_time", minutes=30); post("command", type="sub_time", minutes=10)
    post("command", type="lock"); post("command", type="unlock"); post("command", type="pause"); post("command", type="resume")
    post("limit", weekday=90, weekend=150); post("profile", name="Bình Bí Mật", age=12)
    rid = a.post("/api/device/requests", headers=h, json={"kind": "more_time", "minutes": 15, "reason": "x"}).json()["request_id"]
    p.post(f"/requests/{rid}/answer", data={"csrf": t, "decision": "approve"}); post("wipe")
    log = {i["action"]: " | ".join(i["changed"]) for i in reversed(a.get("/api/device/me/audit", headers=h).json())}
    assert "+0 phút → giờ cộng thêm hôm nay +30 phút" in log["command_add_time"]
    assert "+30 phút → giờ cộng thêm hôm nay +20 phút" in log["command_sub_time"]
    assert log["command_lock"] == "Máy An: không khóa từ xa → đang khóa từ xa"
    assert log["command_unlock"] == "Máy An: đang khóa từ xa → không khóa từ xa"
    assert log["command_pause"].endswith("còn 0 phút → tạm nghỉ còn 120 phút") and log["command_resume"].endswith("→ tạm nghỉ còn 0 phút")
    assert "Giới hạn ngày thường (phút): 120 → 90" in log["policy_update"]
    assert "Tên: " in log["profile_update"] and "→ Bình Bí Mật" in log["profile_update"] and "→ 12" in log["profile_update"]
    assert log["request_approved"] == "đang chờ → đã duyệt, giờ cộng thêm hôm nay +20 → +35 phút"
    assert log["data_wiped"].endswith("1 yêu cầu → 0 sự kiện, 0 yêu cầu")
    with m.SessionLocal() as db:   # mọi dòng đều có thời điểm, IP; tên trẻ không nằm dạng rõ trong tệp CSDL
        assert all(x.ts and x.ip for x in db.scalars(select(m.Audit).where(m.Audit.target == f"child:{cid}")))
        path = db.get_bind().url.database
    raw = [r[0] for r in sqlite3.connect(path).execute("select new from audit_log where action='profile_update'")]
    assert raw and all("Bí Mật" not in r for r in raw)


def test_changes_reads_old_rows():
    assert m.changes("Máy cũ", "Máy mới") == ["Máy cũ → Máy mới"]
    assert m.changes(None, json.dumps({"a": 1})) == ["tạo mới"]


def _expire(cookie):
    with m.SessionLocal() as db:
        d = db.scalar(select(m.Device).where(m.Device.token_hash == m.sha(cookie)))
        d.token_expires = m.now() - dt.timedelta(seconds=1); db.commit(); return d.id


def test_kid_access_token_expires_refreshes_and_revokes():
    p = TestClient(m.app); cid, t = setup(p, "kidtok@b.vn")
    loc = p.post(f"/children/{cid}/enroll", data={"csrf": t}, follow_redirects=False).headers["location"]
    k = TestClient(m.app)
    k.post("/kid/pair", data={"code": loc.split("code=")[1], "agree": "on"}, follow_redirects=False)
    tok, rtok = k.cookies["ogk_kid"], k.cookies["ogk_kid_refresh"]
    with m.SessionLocal() as db:
        d = db.scalar(select(m.Device).where(m.Device.token_hash == m.sha(tok)))
        assert dt.timedelta(minutes=14) < d.token_expires - m.now() <= dt.timedelta(minutes=15)
    form = csrf(k.get("/kid/home").text)
    did = _expire(tok)
    only_access = TestClient(m.app, cookies={"ogk_kid": tok})
    assert only_access.get("/kid/home", follow_redirects=False).status_code == 303                    # hết hạn, không có refresh
    assert TestClient(m.app).get("/api/device/policy", headers={"Authorization": "Bearer " + tok}).status_code == 401
    r = k.post("/kid/request", data={"csrf": form, "kind": "more_time", "minutes": 5}, follow_redirects=False)
    assert r.headers["location"].endswith("m=sent")                                                 # biểu mẫu mở sẵn vẫn gửi được
    new = k.cookies["ogk_kid"]
    assert new != tok and k.get("/kid/home", follow_redirects=False).status_code == 200
    stale = TestClient(m.app, cookies={"ogk_kid": tok, "ogk_kid_refresh": rtok})                       # yêu cầu gửi song song
    assert stale.get("/kid/home", follow_redirects=False).status_code == 200
    assert k.get("/kid/home", follow_redirects=False).status_code == 200                             # không bị mất ghép đôi
    p.post(f"/children/{cid}/devices/{did}/revoke", data={"csrf": t})
    assert k.get("/kid/home", follow_redirects=False).status_code == 303


def test_kid_device_without_expiry_must_pair_again():
    with m.SessionLocal() as db:
        c = db.scalar(select(m.Child)) or pytest.skip("chưa có trẻ")
        db.add(m.Device(child_id=c.id, name="web cũ", token_hash=m.sha("tok-cu"), refresh_hash=m.sha("x"), token_expires=None, fp_hash="f")); db.commit()
    assert TestClient(m.app, cookies={"ogk_kid": "tok-cu"}).get("/kid/home", follow_redirects=False).status_code == 303


@pytest.mark.parametrize("used,limit,mood,words", [
    (30, 120, "happy", "còn 90 phút"), (100, 120, "calm", "Sắp hết giờ"), (130, 120, "sleepy", "dùng hết 120 phút"), (30, 0, "happy", "30 phút")])
def test_report_picture_states(used, limit, mood, words):
    pic = report_picture({"used_today": used, "daily_limit_min": limit, "group_today": {"game": 20, "study": 10}})
    assert pic["mood"] == mood and words in pic["text"] and 0 <= pic["pct"] <= 100
    assert [(b["label"], b["frac"]) for b in pic["bars"]] == [("Học tập", 0.5), ("Giải trí", 0.0), ("Trò chơi", 1.0)]


def test_report_picture_offline():
    assert all(b["min"] == 0 for b in report_picture({"used_today": 5, "daily_limit_min": 60})["bars"])


def test_kid_screens_show_local_time():
    from agent.tray_ui import format_audit_text, format_requests_text
    ts = "2026-12-29T08:13:05Z"
    local = dt.datetime(2026, 12, 29, 8, 13, tzinfo=dt.timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")
    assert local in format_audit_text([{"ts": ts, "label": "Khóa máy"}])
    assert local in format_requests_text([{"created_at": ts, "kind": "unlock", "status": "pending"}])
    assert "[] Khóa máy" in format_audit_text([{"label": "Khóa máy"}])
