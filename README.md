# Người Bạn Đồng Hành (OpenGuard Kids) — Server, Dashboard & Endpoint Agent

Hệ thống quản lý, đồng hành và bảo vệ trẻ em trên máy tính theo định hướng **minh bạch, đồng thuận (anti-stalkerware)** và **tối thiểu hóa dữ liệu**.

## 1. Khởi chạy Server & Dashboard

```bash
pip install -r requirements.txt -r agent/requirements.txt
python scripts/seed_demo.py          # (Tùy chọn) Tạo tài khoản mẫu phuhuynh@demo.vn / matkhau-demo-123
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

- Mở `http://localhost:8000`, đăng nhập hoặc tạo tài khoản phụ huynh, thêm hồ sơ bé, vào **«Hồ sơ & Độ tuổi»** để lấy mã ghép đôi 8 ký tự.
- Khi triển khai thực tế: chạy sau HTTPS (reverse proxy hoặc `--ssl-keyfile/--ssl-certfile`) và đặt `OGK_SECURE=1`.
- Khóa ký chính sách tự sinh tại `ogk_ed25519.pem` ở lần chạy đầu (đã được loại khỏi Git qua `.gitignore` — giữ bí mật file này).
- Biến môi trường Server: `OGK_DB`, `OGK_KEY`, `OGK_TZ_HOURS` (mặc định `7`), `OGK_SECURE`.

## 2. Chạy Endpoint Agent & Giao diện Tray trên máy của bé (Windows 10/11)

```powershell
# Đặt thư mục dữ liệu cục bộ nếu không chạy quyền Administrator
$env:OGK_AGENT_DIR = ".\agent_data"

# Bước 1: Ghép đôi một lần bằng mã 8 ký tự
python -m agent.service --server http://<IP_SERVER>:8000 --enroll <MA_8_KY_TU>

# Bước 2: Chạy Agent (dùng cổng 53 khi chạy quyền Admin, hoặc 5353 khi test user thường)
python -m agent.service --server http://<IP_SERVER>:8000 --console --dns-port 5353

# Bước 3: Mở giao diện minh bạch cho trẻ ở cửa sổ khác
python -m agent.tray_ui --data-dir .\agent_data
```

## 3. Demo nhanh hai vai trò trên trình duyệt (không cần máy thứ hai)

1. Phụ huynh vào `http://localhost:8000`, thêm ứng dụng ở tab **«Ứng dụng & Khung giờ»**, tạo mã ở tab **«Hồ sơ & Độ tuổi»**.
2. Mở tab ẩn danh vào `http://localhost:8000/kid`, nhập mã ghép đôi và tick đồng ý.
3. Bé gửi yêu cầu hoặc bấm **«Ghi nhận»** ở mục mô phỏng; Phụ huynh duyệt, cộng giờ hoặc khóa máy — trạng thái tự đồng bộ sau vài giây.

## 4. Kiểm thử tự động

```bash
python -m pytest -v tests
```

## 5. Giao thức API cho Agent

| Endpoint | Chức năng |
|---|---|
| `POST /api/device/enroll` | Ghép đôi bằng mã 8 ký tự dùng 1 lần, cấp Access Token (15 phút), Refresh Token và khóa công khai Ed25519 |
| `POST /api/device/refresh` | Xoay vòng cặp Access Token & Refresh Token khi hết hạn |
| `POST /api/device/heartbeat` | Định kỳ mỗi 60 giây: đồng bộ phiên bản luật, kiểm tra lệch giờ hệ thống, nhận lệnh dự phòng & gửi `acks` |
| `GET /api/device/policy` | Tải chính sách JSON chuẩn hóa kèm chữ ký số **Ed25519** |
| `POST /api/device/events` | Gửi lô tối đa 200 sự kiện (idempotent theo `event_id`; từ chối URL đầy đủ theo NT2) |
| `POST /api/device/requests` | Bé gửi yêu cầu `more_time`, `open_app`, hoặc `unblock_domain` |
| `GET /api/device/me/report`, `/me/audit` | Bé xem lại đúng báo cáo thời lượng và nhật ký thay đổi luật của mình (NT5) |
| `WS /ws/device` | Đẩy tức thời (`< 1s`) lệnh `lock`, `unlock`, `add_time`, `wipe_local` và tín hiệu `sync_policy` |

## 6. Tài liệu kỹ thuật trong `docs/`

- `docs/ARCHITECTURE.md`: Kiến trúc chi tiết, luồng dữ liệu, cơ chế đồng bộ đa luồng và sổ theo dõi nợ kỹ thuật.
- `docs/THREATMODEL.md`: Phân tích mối đe dọa STRIDE & checklist OWASP ASVS.
- `docs/PRIVACY.md`: Chính sách tối thiểu hóa dữ liệu (lưu tối đa 90 ngày) & bản giải thích dành cho trẻ em.
