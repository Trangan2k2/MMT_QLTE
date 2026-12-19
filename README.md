# Người Bạn Đồng Hành (OpenGuard Kids — OGK)

Hệ thống quản lý, đồng hành và bảo vệ trẻ em trên máy tính theo định hướng **minh bạch, đồng thuận (anti-stalkerware)** và **tối thiểu hóa dữ liệu** (không chụp màn hình, không đọc tin nhắn, không lưu URL đầy đủ).

---

## 1. Yêu cầu hệ thống

- **Python 3.11+** (khuyến nghị 3.11 – 3.14) kèm `pip` và `venv`.
- **Hệ điều hành**:
  - **Server & Web Demo (`/kid`)**: chạy được trên Windows, Linux và macOS.
  - **Endpoint Agent & Giao diện Tray (`agent/`)**: thiết kế chính cho **Windows 10/11** (hỗ trợ chạy thử ở chế độ `--console` trên Linux/macOS nếu cài sẵn `tk` cho `tkinter`).
- **Git** để tải mã nguồn.

---

## 2. Cài đặt nhanh (Từ đầu cho người muốn test)

### Bước 1: Clone mã nguồn & tạo môi trường ảo

**Trên Linux / macOS:**
```bash
git clone git@github.com:Trangan2k2/MMT_QLTE.git
cd MMT_QLTE
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r agent/requirements.txt
```

**Trên Windows (PowerShell):**
```powershell
git clone git@github.com:Trangan2k2/MMT_QLTE.git
cd MMT_QLTE
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r agent/requirements.txt
```

> **Lưu ý trên Windows**: Nếu PowerShell báo lỗi chặn chạy script khi kích hoạt `.venv`, chạy 1 lần:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### Bước 2: (Tùy chọn) Tạo dữ liệu mẫu 7 ngày

Tạo sẵn tài khoản phụ huynh mẫu, hồ sơ **Bé An**, 4 ứng dụng, dữ liệu hoạt động 7 ngày và 2 yêu cầu đang chờ duyệt:

```bash
python scripts/seed_demo.py
```

- **Tài khoản mẫu**: `phuhuynh@demo.vn` / `matkhau-demo-123`
- Nếu muốn tạo lại từ đầu: tắt server, xóa file `ogk.db` rồi chạy lại `python scripts/seed_demo.py`.

### Bước 3: Khởi chạy Server & Dashboard

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Mở trình duyệt tại **`http://localhost:8000`** để đăng nhập (hoặc tự đăng ký tài khoản phụ huynh mới với mật khẩu ≥ 10 ký tự).

> **Lưu ý bảo mật**:
> - Ở lần chạy đầu, server tự sinh khóa ký số Ed25519 tại `ogk_ed25519.pem` và CSDL tại `ogk.db` (cả hai đều đã có trong `.gitignore`, **không commit** lên Git).
> - Khi triển khai thực tế: chạy sau HTTPS (reverse proxy hoặc `--ssl-keyfile/--ssl-certfile`) và đặt `OGK_SECURE=1`.

### Bước 4: (Khuyến nghị triển khai) Chạy bằng Docker Compose + Caddy HTTPS

Triển khai trọn gói `ogk-server` phía sau reverse proxy **Caddy** tự cấp TLS/HTTPS (hỗ trợ cả HTTP và WebSocket `/ws/device`):

```bash
# Khởi chạy ở chế độ nền (mặc định dùng chứng chỉ nội bộ cho localhost)
docker compose up -d --build

# (Tùy chọn) Tạo dữ liệu mẫu 7 ngày trong container
docker compose exec ogk-server python scripts/seed_demo.py
```

- Truy cập **`https://localhost`** (với LAN/máy nội bộ, đặt `OGK_SITE_ADDRESS` là địa chỉ IP hoặc tên miền nội bộ, Caddy sẽ tự cấp chứng chỉ nội bộ; với tên miền công khai, Caddy tự cấp chứng chỉ HTTPS qua ACME/Let's Encrypt):
  ```bash
  OGK_SITE_ADDRESS=ogk.example.com docker compose up -d --build
  ```
- Kiểm tra trạng thái dịch vụ: `docker compose ps` (endpoint healthcheck nội bộ: `GET /healthz`).
- Dữ liệu bền vững (CSDL `ogk.db`, khóa `ogk_ed25519.pem` và chứng chỉ Caddy) được lưu trong các named volumes `ogk_data`, `caddy_data`, `caddy_config`.

---

## 3. Hướng dẫn Test các kịch bản chính

### Cách A: Test nhanh 2 vai trò chỉ bằng trình duyệt (không cần máy thứ 2)

Phù hợp để kiểm tra nhanh toàn bộ luồng nghiệp vụ mà không cần quyền Administrator:

1. **Cửa sổ 1 (Phụ huynh)** — vào `http://localhost:8000`:
   - Đăng nhập bằng tài khoản mẫu (`phuhuynh@demo.vn` / `matkhau-demo-123`) hoặc tạo tài khoản & hồ sơ bé mới.
   - Vào tab **«Ứng dụng & Khung giờ»**: thử thêm/bật-tắt/xóa ứng dụng, đổi giới hạn ngày hoặc lịch tuần `7×48`.
   - Vào tab **«Lọc web»**: thử đổi mức *Chặn / Hạn chế / Cho phép*, thêm tên miền ngoại lệ (`exempt`) hoặc chặn thủ công (`custom_block`).
   - Vào tab **«Hồ sơ & Độ tuổi»** → bấm **«Tạo mã ghép đôi»** để lấy mã 8 ký tự (có hiệu lực 10 phút, dùng 1 lần).
2. **Cửa sổ 2 (Ẩn danh — Vai trò Trẻ)** — vào `http://localhost:8000/kid`:
   - Nhập mã ghép đôi 8 ký tự, đặt tên máy, **tick đồng ý** rồi bấm ghép đôi.
   - Gửi yêu cầu **Xin thêm giờ / Xin mở ứng dụng / Báo chặn nhầm**, hoặc dùng mục mô phỏng mở ứng dụng để gửi thời lượng về Server.
3. **Kiểm chứng đồng bộ & quản trị**:
   - Quay lại cửa sổ Phụ huynh: duyệt yêu cầu ở tab **«Yêu cầu»**, thử **Khóa máy / Mở khóa / Cộng giờ / Đổi tên / Thu hồi thiết bị** ở tab **«Điều khiển từ xa»**, xem thống kê và tải **CSV** ở tab **«Báo cáo»**.
   - Cửa sổ `/kid` của bé tự cập nhật trạng thái sau vài giây và bé có thể xem cùng báo cáo/nhật ký thay đổi luật (minh bạch NT5).

### Cách B: Test Endpoint Agent + DNS Proxy + Giao diện Tray thật

Mở **3 cửa sổ terminal** riêng (đều đã kích hoạt `.venv`), trong khi Server đang chạy ở cổng `8000`:

#### Terminal 1 — Ghép đôi & chạy Agent

**Windows PowerShell:**
```powershell
# Lưu dữ liệu cục bộ để không cần quyền Administrator khi test
$env:OGK_AGENT_DIR = ".\agent_data"

# 1. Ghép đôi 1 lần bằng mã 8 ký tự lấy từ Dashboard -> «Hồ sơ & Độ tuổi»
python -m agent.service --server http://127.0.0.1:8000 --enroll <MA_8_KY_TU>

# 2. Chạy Agent (dùng --dns-port 15353 khi test user thường, tránh 5353 của mDNS; hoặc 53 khi chạy quyền Admin)
python -m agent.service --server http://127.0.0.1:8000 --console --dns-port 15353
```

**Linux / macOS:**
```bash
export OGK_AGENT_DIR="./agent_data"
python -m agent.service --server http://127.0.0.1:8000 --enroll <MA_8_KY_TU>
python -m agent.service --server http://127.0.0.1:8000 --console --dns-port 15353
```

*(Nếu chạy Agent trên máy khác trong cùng mạng LAN, thay `127.0.0.1` bằng `<IP_LAN_CUA_SERVER>`).*

> **Tiện ích bổ trợ trên Windows & tính mã băm `.exe`**:
> - `scripts/ogk_service.ps1`: cài đặt, gỡ bỏ và quản lý Windows Service **`OGKService`** cho Endpoint Agent.
> - `scripts/windows_dns.ps1`: cấu hình / khôi phục DNS cục bộ trỏ về DNS Proxy của Agent trên Windows.
> - Tính **SHA-256** cho tệp thực thi: chạy `python -m agent.hash_tool` từ dòng lệnh, hoặc bấm nút chọn file `.exe` trực tiếp ngay trên tab **«Ứng dụng & Khung giờ»** của Dashboard.

#### Terminal 2 — Mở giao diện minh bạch cho trẻ (Tray UI)

```bash
python -m agent.tray_ui --data-dir ./agent_data
```

- Giao diện sẽ tự động đọc `ipc_token` từ `agent_data/agent.db`, có 3 tab (**Tổng quan**, **Báo cáo của em**, **Nhật ký luật** — NT5), hiện cảnh báo mốc sắp hết giờ (`10p/5p/1p`), thanh thông báo khi có trang/app vừa bị chặn kèm nút **«Xin mở ngay»**, và cho phép bé gửi 3 loại yêu cầu (`Xin thêm giờ`, `Xin mở ứng dụng`, `Trang bị chặn nhầm?`).
- Khi phụ huynh bấm đổi luật, khóa máy hoặc duyệt yêu cầu trên Dashboard, Agent nhận tín hiệu tức thời (`< 1s`) qua WebSocket `/ws/device`.

#### Terminal 3 — (Tùy chọn) Test lọc DNS Proxy cục bộ

Khi Agent đang chạy DNS ở cổng `15353`, bạn có thể kiểm tra trực tiếp phản hồi DNS:

- **Linux / macOS (`dig`)**:
  ```bash
  dig @127.0.0.1 -p 15353 111.gov.vn        # NT6 luôn cho phép
  dig @127.0.0.1 -p 15353 dns.google        # DoH bị chặn (NXDOMAIN)
  dig @127.0.0.1 -p 15353 www.google.com    # Ép IP SafeSearch khi bật SafeSearch
  ```
- **Windows (PowerShell)**:
  ```powershell
  nslookup -port=15353 dns.google 127.0.0.1
  ```

---

## 4. Chạy bộ kiểm thử tự động (Pytest)

Bộ test tự động cô lập hoàn toàn CSDL và khóa ký vào thư mục tạm (`tempfile`), không làm ảnh hưởng `ogk.db`:

```bash
python -m pytest -v tests
```

Kết quả mong đợi: **58/58 PASSED** (bao gồm kiểm thử DNS Proxy, `custom_block`/NT6, AppController đa tiến trình & SHA-256, ScreenTime chống chỉnh giờ, IPC Tray báo cáo/nhật ký/cảnh báo, WebSocket realtime, thông báo live phụ huynh, quản lý thiết bị/app/domain, Windows DNS/Service `OGKService`, công cụ SHA-256 GUI/CLI, cấu hình Docker Compose/Caddy, chống IDOR/CSRF/Brute-force và xuất CSV an toàn).

---

## 5. Biến môi trường cấu hình

| Biến môi trường | Mặc định | Mô tả |
|---|---|---|
| `OGK_DB` | `sqlite:///ogk.db` | Chuỗi kết nối SQLite của Server |
| `OGK_KEY` | `ogk_ed25519.pem` | Đường dẫn khóa riêng Ed25519 ký chính sách |
| `OGK_TZ_HOURS` | `7` | Múi giờ gia đình (UTC+7 cho Việt Nam) |
| `OGK_SECURE` | *(trống)* | Đặt `1` khi chạy sau HTTPS để bật cờ `Secure` cho cookie (và tin `X-Forwarded-For`) |
| `OGK_TRUST_PROXY` | *(trống)* | Đặt `1` khi chạy sau reverse proxy (như Caddy) để đọc IP client thật từ `X-Forwarded-For` |
| `OGK_AGENT_DIR` | `%ProgramData%\OpenGuardKids` (Windows) | Thư mục lưu `agent.db` cục bộ của Agent |
| `OGK_IPC_TOKEN` | *(tự sinh trong `agent.db`)* | Khóa xác thực IPC thủ công (không cần đặt khi dùng `--data-dir`) |

---

## 6. Giao thức API cho Agent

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

---

## 7. Xử lý sự cố thường gặp khi test

- **Lỗi `PermissionError` khi chạy DNS cổng 53**: Chuyển sang `--dns-port 15353` khi test bằng tài khoản thường (tránh cổng `5353` của mDNS/`avahi-daemon`), hoặc chạy terminal bằng quyền Administrator/root nếu muốn nghe cổng 53.
- **Lỗi `Address already in use` trên cổng `8000`**: Đổi cổng chạy server, ví dụ `uvicorn app.main:app --port 8001` (và truyền `--server http://127.0.0.1:8001` cho Agent).
- **Tray UI báo «Không kết nối được tới Service cục bộ»**: Đảm bảo `agent.service` đang chạy và truyền đúng cùng `--data-dir` với `OGK_AGENT_DIR`.
- **Lỗi thiếu `tkinter` trên Linux**: Cài thêm gói hệ thống `sudo apt install python3-tk` (Ubuntu/Debian) hoặc `sudo pacman -S tk` (Arch).
- **Đăng nhập sai 5 lần bị khóa 15 phút**: Đây là cơ chế chống brute-force; khi test cục bộ có thể chờ 15 phút hoặc xóa `ogk.db` và seed lại.

---

## 8. Tài liệu kỹ thuật trong `docs/`

- `docs/ARCHITECTURE.md`: Kiến trúc chi tiết, luồng dữ liệu, cơ chế đồng bộ đa luồng và sổ theo dõi nợ kỹ thuật.
- `docs/THREATMODEL.md`: Phân tích mối đe dọa STRIDE & checklist OWASP ASVS.
- `docs/PRIVACY.md`: Chính sách tối thiểu hóa dữ liệu (lưu tối đa 90 ngày) & bản giải thích dành cho trẻ em.
