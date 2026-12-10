"""Tạo tài khoản và dữ liệu mẫu 7 ngày (giả lập máy của bé gửi hoạt động).
Chạy từ thư mục ogk, khi đã bật môi trường ảo:  python scripts/seed_demo.py
"""
import sys, os, re, random, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi.testclient import TestClient
from app.main import app, TZ

EMAIL, PW = "phuhuynh@demo.vn", "matkhau-demo-123"
c = TestClient(app)
csrf = lambda html: re.search(r'name="csrf" value="([0-9a-f]+)"', html).group(1)

r = c.post("/register", data={"email": EMAIL, "password": PW}, follow_redirects=False)
if r.status_code != 303:   # đã có tài khoản thì đăng nhập
    r = c.post("/login", data={"email": EMAIL, "password": PW}, follow_redirects=False)
    if r.status_code != 303: sys.exit("Không đăng nhập được tài khoản mẫu. Xóa file ogk.db rồi chạy lại.")
if c.get("/dashboard", follow_redirects=False).status_code == 303:
    sys.exit("Dữ liệu mẫu đã có sẵn. Muốn tạo lại thì tắt server, xóa ogk.db, bật server rồi chạy lại script.")

t = csrf(c.get("/dashboard").text)
r = c.post("/children", data={"csrf": t, "name": "Bé An", "age": 11}, follow_redirects=True)
cid = int(re.search(r"/children/(\d+)", str(r.url)).group(1)); t = csrf(r.text)

APPS = [("Phần mềm học Toán", "math.exe", "study", (40, 90)), ("Trình duyệt (đã lọc web)", "browser.exe", "study", (20, 60)),
        ("Trình xem video", "video.exe", "fun", (20, 55)), ("Game xếp hình", "puzzle.exe", "game", (30, 45))]
for name, exe, grp, _ in APPS:
    c.post(f"/children/{cid}/apps/add", data={"csrf": t, "name": name, "exe": exe, "group": grp})

code = re.search(r'class="code">([A-Z0-9]{8})', c.post(f"/children/{cid}/enroll", data={"csrf": t}, follow_redirects=True).text).group(1)
dev = c.post("/api/device/enroll", json={"code": code, "fingerprint": "demo-pc", "name": "PC-Phòng-học"}).json()
H = {"Authorization": "Bearer " + dev["token"]}

today = (dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + TZ).date()
events = []
for i in range(7):
    day = today - dt.timedelta(days=i); weekend = day.weekday() >= 5
    for j, (_, exe, grp, (lo, hi)) in enumerate(APPS):
        if grp == "game" and not weekend: continue
        mins = random.randint(lo, hi) * (1.5 if weekend and grp != "study" else 1) if i else random.randint(lo, hi) // 2
        ts = (dt.datetime.combine(day, dt.time(2 + j, 0)) ).isoformat() + "Z"   # 09:00 giờ địa phương trở đi (UTC+7)
        events.append({"event_id": f"seed{i}{j}{random.randint(10000, 99999)}", "ts": ts, "type": "app_stop",
                       "subject": exe, "duration_sec": int(mins) * 60})
c.post("/api/device/events", headers=H, json={"events": events})
c.post("/api/device/requests", headers=H, json={"kind": "more_time", "minutes": 20, "reason": "Con cần hoàn thành bài thuyết trình nhóm môn Khoa học."})
c.post("/api/device/requests", headers=H, json={"kind": "open_app", "subject": "puzzle.exe", "reason": "Con đã làm xong bài tập rồi ạ."})
c.post("/api/device/heartbeat", headers=H, json={"policy_version": 1})

print(f"Xong. Đăng nhập tại http://localhost:8000\n  Email: {EMAIL}\n  Mật khẩu: {PW}")
