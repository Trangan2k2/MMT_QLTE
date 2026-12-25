import os, re, json, base64, tempfile, datetime as dt
d = tempfile.mkdtemp()
os.environ["OGK_DB"] = f"sqlite:///{d}/t.db"; os.environ["OGK_KEY"] = f"{d}/k.pem"
from fastapi.testclient import TestClient
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from app.main import app, canon

def csrf(html): return re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)

def setup(c, email="a@b.vn"):
    c.post("/register", data={"email": email, "password": "matkhau-dai-123"}, follow_redirects=False)
    r = c.get("/dashboard"); t = csrf(r.text)
    r = c.post("/children", data={"csrf": t, "name": "Bé An", "age": 11}, follow_redirects=True)
    cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1)); return cid, csrf(r.text)

def pair(c, cid, t):
    r = c.post(f"/children/{cid}/enroll", data={"csrf": t}, follow_redirects=True)
    code = re.search(r'class="code">([A-Z0-9]{8})', r.text).group(1)
    return c.post("/api/device/enroll", json={"code": code, "fingerprint": "fp-1"}).json()

def test_full_flow():
    c = TestClient(app); cid, t = setup(c)
    for tab in ["overview", "apps", "web", "report", "requests", "remote", "profile"]:
        assert c.get(f"/children/{cid}?tab={tab}").status_code == 200
    dev = pair(c, cid, t); H = {"Authorization": "Bearer " + dev["token"]}
    assert c.post("/api/device/enroll", json={"code": "AAAAAAAA", "fingerprint": "x"}).status_code == 400
    # chính sách có chữ ký hợp lệ
    pol = c.get("/api/device/policy", headers=H).json()
    Ed25519PublicKey.from_public_bytes(base64.b64decode(dev["pubkey"])).verify(base64.b64decode(pol["sig"]), canon(pol["policy"]))
    # thêm app, gửi sự kiện, idempotency
    c.post(f"/children/{cid}/apps/add", data={"csrf": t, "name": "Toán", "exe": "math.exe", "group": "study"})
    ev = {"event_id": "01HXAAAAAAAA", "ts": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"), "type": "app_stop", "subject": "math.exe", "duration_sec": 1800}
    for _ in range(2): assert c.post("/api/device/events", headers=H, json={"events": [ev]}).status_code == 200
    rep = c.get("/api/device/me/report", headers=H).json(); assert sum(d["min"] for d in rep["week"]) == 30
    bad = {**ev, "event_id": "01HXBBBBBBBB", "subject": "youtube.com/watch?v=1"}   # URL đầy đủ phải bị từ chối (NT2)
    assert c.post("/api/device/events", headers=H, json={"events": [bad]}).status_code == 422
    # yêu cầu của bé, phụ huynh duyệt, lệnh về heartbeat
    rid = c.post("/api/device/requests", headers=H, json={"kind": "more_time", "reason": "Làm bài", "minutes": 20}).json()["request_id"]
    c.post(f"/requests/{rid}/answer", data={"csrf": t, "decision": "approve"})
    hb = c.post("/api/device/heartbeat", headers=H, json={"policy_version": 1}).json()
    assert hb["commands"][0]["type"] == "add_time" and hb["commands"][0]["minutes"] == 20
    assert hb["latest_policy_version"] >= 2
    # lọc web, nhật ký minh bạch
    c.post(f"/children/{cid}/web", data={"csrf": t, "cat_adult": "block", "cat_social": "allow", "safesearch": "on"})
    assert c.get("/api/device/policy", headers=H).json()["policy"]["web"]["social"] == "allow"
    assert any(a["action"] == "policy_update" for a in c.get("/api/device/me/audit", headers=H).json())

def test_security():
    c1, c2 = TestClient(app), TestClient(app)
    cid, t = setup(c1, "p1@b.vn"); setup(c2, "p2@b.vn")
    assert c2.get(f"/children/{cid}").status_code == 404                                    # IDOR
    assert c1.post(f"/children/{cid}/limit", data={"daily": 10}).status_code == 403          # thiếu CSRF
    assert TestClient(app).get("/dashboard", follow_redirects=False).status_code == 303      # chưa đăng nhập
    assert c1.get("/api/device/policy").status_code == 401
    c3 = TestClient(app)
    for _ in range(5): c3.post("/login", data={"email": "p1@b.vn", "password": "sai-mat-khau"})
    assert c3.post("/login", data={"email": "p1@b.vn", "password": "matkhau-dai-123"}).status_code == 429   # khóa tài khoản

def test_websocket_push():
    c = TestClient(app); cid, t = setup(c, "ws@b.vn"); dev = pair(c, cid, t)
    H = {"Authorization": "Bearer " + dev["token"]}
    with c.websocket_connect("/ws/device", headers=H) as ws:
        c.post(f"/children/{cid}/command", data={"csrf": t, "type": "lock"})
        assert ws.receive_json()["type"] == "lock"

        # Đổi chính sách đẩy sync_policy tức thời qua WebSocket
        c.post(f"/children/{cid}/limit", data={"csrf": t, "daily": 90})
        msg_pol = ws.receive_json()
        assert msg_pol["type"] == "sync_policy" and msg_pol["version"] >= 2

        # Duyệt xin thêm giờ đẩy lệnh add_time tức thời qua WebSocket
        rid = c.post("/api/device/requests", headers=H, json={"kind": "more_time", "reason": "Học nhóm", "minutes": 25}).json()["request_id"]
        c.post(f"/requests/{rid}/answer", data={"csrf": t, "decision": "approve"})
        msg_add = ws.receive_json()
        assert msg_add["type"] == "add_time" and msg_add["minutes"] == 25

        # Duyệt mở chặn tên miền đẩy sync_policy tức thời qua WebSocket
        rid2 = c.post("/api/device/requests", headers=H, json={"kind": "unblock_domain", "subject": "vietjack.com", "reason": "Tài liệu"}).json()["request_id"]
        c.post(f"/requests/{rid2}/answer", data={"csrf": t, "decision": "approve"})
        assert ws.receive_json()["type"] == "sync_policy"

def test_kid_web():
    p, k = TestClient(app), TestClient(app)
    cid, t = setup(p, "kid@b.vn")
    p.post(f"/children/{cid}/groups", data={"csrf": t, "gid": "study", "start": "00:00", "end": "23:59",
                                            **{f"d{i}": "on" for i in range(7)}})
    p.post(f"/children/{cid}/apps/add", data={"csrf": t, "name": "Toán", "exe": "math.exe", "group": "study"})
    code = re.search(r'class="code">([A-Z0-9]{8})', p.post(f"/children/{cid}/enroll", data={"csrf": t}, follow_redirects=True).text).group(1)
    assert k.post("/kid/pair", data={"code": code, "name": "Máy bạn"}).status_code == 400            # chưa đồng ý
    assert k.post("/kid/pair", data={"code": "ZZZZZZZZ", "agree": "on"}).status_code == 400           # mã sai
    assert k.post("/kid/pair", data={"code": code, "agree": "on"}, follow_redirects=False).status_code == 303
    h = k.get("/kid/home"); kt = csrf(h.text); assert "Chào Bé An" in h.text
    assert k.post("/kid/request", data={"kind": "more_time", "minutes": 20, "reason": "Làm bài"}).status_code == 403   # thiếu CSRF
    k.post("/kid/request", data={"csrf": kt, "kind": "more_time", "minutes": 20, "reason": "Làm bài"})
    rev0 = k.post("/kid/state", headers={"x-csrf": kt}).json()["rev"]
    rid = int(re.search(r"/requests/(\d+)/answer", p.get(f"/children/{cid}?tab=requests").text).group(1))
    p.post(f"/requests/{rid}/answer", data={"csrf": t, "decision": "approve"})
    assert k.post("/kid/state", headers={"x-csrf": kt}).json()["rev"] != rev0                          # trang của bé tự cập nhật
    assert "cộng thêm 20 phút" in k.get("/kid/home").text
    k.post("/kid/simulate", data={"csrf": kt, "exe": "math.exe", "minutes": 25})
    assert "25p" in p.get(f"/children/{cid}?tab=report").text
    p.post(f"/children/{cid}/command", data={"csrf": t, "type": "lock"})
    assert "Máy đang bị phụ huynh khóa" in k.get("/kid/home").text
    assert "cannot" not in k.post("/kid/simulate", data={"csrf": kt, "exe": "math.exe", "minutes": 5}, follow_redirects=True).text
    assert "chưa dùng được" in k.get("/kid/home?m=locked").text


def test_device_app_domain_management_and_safe_csv():
    c = TestClient(app); cid, t = setup(c, "mgmt@b.vn")
    d1 = pair(c, cid, t); d2 = pair(c, cid, t)
    h1 = {"Authorization": "Bearer " + d1["token"]}
    h2 = {"Authorization": "Bearer " + d2["token"]}

    # Chỉ d1 heartbeat -> trên tab remote d1 online, d2 ngoại tuyến
    c.post("/api/device/heartbeat", headers=h1, json={"policy_version": 1})
    remote_html = c.get(f"/children/{cid}?tab=remote").text
    assert "online" in remote_html and "ngoại tuyến" in remote_html

    # Đổi tên và thu hồi thiết bị d2 -> d2 bị 401 ở API & refresh
    r_ren = c.post(f"/children/{cid}/devices/{d2['device_id']}/rename", data={"csrf": t, "name": "Laptop Học Tập"}, follow_redirects=True)
    assert r_ren.status_code == 200 and "Laptop Học Tập" in r_ren.text
    assert c.post(f"/children/{cid}/devices/{d2['device_id']}/revoke", data={"csrf": t}, follow_redirects=True).status_code == 200
    assert c.get("/api/device/policy", headers=h2).status_code == 401
    assert c.post("/api/device/refresh", json={"refresh_token": d2["refresh_token"]}).status_code == 401
    assert c.get(f"/children/{cid}?tab=profile").status_code == 200  # audit log không lỗi JSON

    # Thêm và xóa ứng dụng
    c.post(f"/children/{cid}/apps/add", data={"csrf": t, "name": '=SUM(A1), "App"', "exe": "calc.exe", "group": "study"})
    ev = {"event_id": "01HXCSV00001", "ts": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
          "type": "app_stop", "subject": "calc.exe", "duration_sec": 600}
    c.post("/api/device/events", headers=h1, json={"events": [ev]})
    csv_text = c.get(f"/children/{cid}/report.csv").text
    assert "'=SUM(A1), \"\"App\"\"" in csv_text

    c.post(f"/children/{cid}/apps/delete", data={"csrf": t, "exe": "calc.exe"})
    pol = c.get("/api/device/policy", headers=h1).json()["policy"]
    assert all(a["exe"] != "calc.exe" for a in pol["apps"])

    # Quản lý danh sách tên miền exempt & custom_block
    assert c.post(f"/children/{cid}/web/domains/add", data={"csrf": t, "list_type": "custom_block", "domain": "111.gov.vn"}).status_code == 422
    assert c.post(f"/children/{cid}/web/domains/add", data={"csrf": t, "list_type": "custom_block", "domain": "https://khong hop le/path"}).status_code == 422
    c.post(f"/children/{cid}/web/domains/add", data={"csrf": t, "list_type": "custom_block", "domain": "example-game.com"})
    c.post(f"/children/{cid}/web/domains/add", data={"csrf": t, "list_type": "exempt", "domain": "study-portal.vn"})
    pol = c.get("/api/device/policy", headers=h1).json()["policy"]
    assert "example-game.com" in pol["custom_block"] and "study-portal.vn" in pol["exempt"]
    c.post(f"/children/{cid}/web/domains/remove", data={"csrf": t, "list_type": "custom_block", "domain": "example-game.com"})
    pol2 = c.get("/api/device/policy", headers=h1).json()["policy"]
    assert "example-game.com" not in pol2["custom_block"]


def test_parent_live_notifications_and_anomalies():
    c1, c2 = TestClient(app), TestClient(app)
    cid, t = setup(c1, "live1@b.vn"); setup(c2, "live2@b.vn")
    dev = pair(c1, cid, t)
    H = {"Authorization": "Bearer " + dev["token"]}

    # Chống IDOR trên /live
    assert c2.get(f"/children/{cid}/live").status_code == 404
    live0 = c1.get(f"/children/{cid}/live").json()
    assert live0["pending"] == 0 and live0["anomalies"] == 0

    # Bé gửi yêu cầu và gửi sự kiện chỉnh giờ bất thường
    c1.post("/api/device/requests", headers=H, json={"kind": "unblock_domain", "subject": "olm.vn", "reason": "Học bài"})
    c1.post("/api/device/events", headers=H, json={"events": [{
        "event_id": "01HXANOM0001",
        "ts": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "type": "clock_anomaly",
        "subject": "rollback",
        "duration_sec": 0,
    }]})

    live1 = c1.get(f"/children/{cid}/live").json()
    assert live1["pending"] == 1 and live1["latest_request"]["subject"] == "olm.vn"
    assert live1["anomalies"] == 1 and live1["latest_anomaly"]["type"] == "clock_anomaly"
    assert "Lệch / chỉnh giờ hệ thống" in c1.get(f"/children/{cid}?tab=overview").text
