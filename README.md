# Người Bạn Đồng Hành (OpenGuard Kids — OGK)

Hệ thống quản lý, đồng hành và bảo vệ trẻ em trên máy tính theo định hướng **minh bạch, đồng thuận (anti-stalkerware)** và **tối thiểu hóa dữ liệu** (không chụp màn hình, không đọc tin nhắn, không lưu URL đầy đủ).

---

## 1. Yêu cầu hệ thống

- **Python 3.11+** (khuyến nghị 3.11 – 3.14) kèm `pip` và `venv`.
- **Hệ điều hành**:
  - **Server & Web Demo (`/kid`)**: Linux, macOS và Windows (hoặc chạy bằng Docker Compose).
  - **Endpoint Agent & Giao diện Tray (`agent/`)**: thiết kế chính cho **Windows 10/11**; vẫn hỗ trợ chạy thử đầy đủ trên Linux/macOS (cần cài gói `tk` nếu dùng cửa sổ `tkinter`).
- **Git** để tải mã nguồn.

---

## 2. Cài đặt môi trường & chạy Server (từ đầu)

### Bước 1: Clone mã nguồn & kích hoạt môi trường ảo `.venv`

> **Quan trọng**: Luôn kích hoạt `.venv` trong mỗi cửa sổ terminal mới trước khi chạy các lệnh `python`, `uvicorn`, hoặc `pytest` (nếu không sẽ gặp `ModuleNotFoundError: No module named 'httpx'`).

**Trên Linux / macOS (`bash` / `zsh`):**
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

*(Nếu PowerShell chặn script kích hoạt `.venv`, chạy 1 lần: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.)*

### Bước 2: (Tùy chọn) Tạo dữ liệu mẫu 7 ngày

```bash
python scripts/seed_demo.py
```

- **Tài khoản mẫu**: `phuhuynh@demo.vn` / `matkhau-demo-123`
- Muốn làm sạch tạo lại: tắt server, xóa `ogk.db` rồi chạy lại lệnh trên.

### Bước 3: Khởi chạy Server & Dashboard

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Mở trình duyệt tại **`http://localhost:8000`** để đăng nhập (hoặc đăng ký tài khoản phụ huynh mới, mật khẩu ≥ 10 ký tự).

> **Lưu ý bảo mật**: Ở lần chạy đầu, server tự sinh khóa ký số Ed25519 tại `ogk_ed25519.pem` và CSDL tại `ogk.db` (cả hai đã nằm trong `.gitignore`, **không commit** lên Git).

---

## 3. Chạy trên máy của bé — Tự động 1 lệnh duy nhất *(Khuyên dùng)*

Mở **1 terminal mới** (đã kích hoạt `.venv` như Bước 1), rồi chạy đúng 1 lệnh:

```bash
python -m agent.start
```

Trình khởi chạy **`agent.start`** sẽ tự động làm toàn bộ thay cho bạn:
1. Tự chọn thư mục dữ liệu cục bộ (`./agent_data` khi chạy user thường — không cần gõ `export OGK_AGENT_DIR` hay `$env:OGK_AGENT_DIR`).
2. **Lần đầu chưa ghép đôi**: tự mở cửa sổ nhập **Địa chỉ Server**, **Tên máy**, **Mã ghép đôi 8 ký tự** (lấy ở tab *«Hồ sơ & Độ tuổi»* trên Dashboard) kèm ô **tick đồng ý** (nguyên tắc minh bạch NT1). Trên Dashboard phụ huynh sẽ tự hiện thông báo ngay khi ghép đôi thành công.
3. Tự nhớ địa chỉ Server trong `agent.db` cho các lần mở sau.
4. Tự chọn cổng DNS trống (`53` nếu có quyền Admin/root, ngược lại tự chọn `15353` / `15354` / `15355` để tránh cổng `5353` của mDNS).
5. **Chống chạy trùng tiến trình**: nếu dịch vụ Agent đã chạy sẵn trên cổng IPC `47831`, lệnh này chỉ mở thêm giao diện Tray mà không bị lỗi `Address already in use`.
6. Tự bật dịch vụ nền + mở giao diện **Người Bạn Đồng Hành — Máy của em** (3 tab: *Tổng quan*, *Báo cáo của em*, *Nhật ký luật*), và tự dừng gọn gàng khi đóng cửa sổ.

Một vài cờ tùy chọn khi cần:
- `python -m agent.start --no-gui` — chạy hoàn toàn bằng dòng lệnh (không mở cửa sổ Tkinter, hữu ích trên máy chủ headless).
- `python -m agent.start --server http://<IP_LAN>:8000` — chỉ định Server trên máy khác trong cùng mạng LAN.
- `python -m agent.start --enroll <MA_8_KY_TU> --agree` — ghép đôi nhanh qua CLI.
- `python -m agent.start --tray-only` — chỉ mở giao diện Tray kết nối tới `OGKService` đang chạy sẵn.

### Cài đặt chạy ngầm vĩnh viễn trên Windows (`OGKService`)

Mở **PowerShell bằng quyền Administrator** tại thư mục dự án (đã kích hoạt `.venv`):

```powershell
# Cài đặt service OGKService (auto-start, rollback DNS khi crash & tự mở Tray UI khi đăng nhập Windows)
.\scripts\ogk_service.ps1 -Action install

# Khởi động / kiểm tra trạng thái / dừng / gỡ cài đặt
.\scripts\ogk_service.ps1 -Action start
.\scripts\ogk_service.ps1 -Action status
.\scripts\ogk_service.ps1 -Action stop
.\scripts\ogk_service.ps1 -Action uninstall
```

*(Khi service chạy ở cổng `53`, `scripts/windows_dns.ps1` tự sao lưu DNS IPv4 cũ rồi trỏ về `127.0.0.1`, và tự khôi phục về DNS gốc/DHCP khi dừng, gỡ cài đặt hoặc gặp sự cố.)*

---

## 4. Demo nhanh 2 vai trò chỉ bằng trình duyệt (không cần máy thứ 2)

Phù hợp để kiểm tra nhanh toàn bộ nghiệp vụ mà không cần mở Agent hay cài `tkinter`:

1. **Cửa sổ 1 (Phụ huynh)** — `http://localhost:8000`:
   - Thêm/bật-tắt/xóa ứng dụng hoặc chọn file **`.exe`** để tự tính **SHA-256** ngay trên trình duyệt ở tab **«Ứng dụng & Khung giờ»** (hỗ trợ cả HTTP LAN nhờ fallback SHA-256 thuần JS).
   - Chỉnh bộ lọc danh mục, danh sách miễn trừ (`exempt`) và chặn thủ công (`custom_block`) ở tab **«Lọc web»**.
   - Lấy mã ghép đôi 8 ký tự ở tab **«Hồ sơ & Độ tuổi»**.
2. **Cửa sổ 2 (Ẩn danh — Vai trò Trẻ)** — `http://localhost:8000/kid`:
   - Nhập mã 8 ký tự, **tick đồng ý**, rồi thử gửi yêu cầu **Xin thêm giờ / Xin mở ứng dụng / Báo chặn nhầm** hoặc mô phỏng dùng ứng dụng.
3. Quay lại cửa sổ Phụ huynh để duyệt yêu cầu, khóa/mở khóa, cộng giờ, đổi tên/thu hồi thiết bị và tải báo cáo **CSV**. Trang `/kid` tự cập nhật sau vài giây.

---

## 5. Chế độ nâng cao & Triển khai HTTPS

### 5.1. Chạy Docker Compose + Caddy HTTPS (Khuyến nghị khi triển khai thật)

Đóng gói `ogk-server` phía sau reverse proxy **Caddy** tự cấp TLS/HTTPS (hỗ trợ HTTP và WebSocket `/ws/device`, tự bật `OGK_SECURE=1` và `OGK_TRUST_PROXY=1`):

```bash
# Khởi chạy ở chế độ nền (mặc định chứng chỉ nội bộ cho https://localhost)
docker compose up -d --build

# (Tùy chọn) Tạo dữ liệu mẫu 7 ngày trong container
docker compose exec ogk-server python scripts/seed_demo.py
```

- Khi dùng tên miền thật (Caddy tự cấp Let's Encrypt) hoặc IP nội bộ:
  ```bash
  OGK_SITE_ADDRESS=ogk.example.com docker compose up -d --build
  ```
- Kiểm tra trạng thái: `docker compose ps` (endpoint healthcheck nội bộ: `GET /healthz`).
- Dữ liệu bền vững nằm trong các named volumes `ogk_data`, `caddy_data`, `caddy_config`.

### 5.2. Chạy riêng từng thành phần bằng CLI (phục vụ debug/bảo vệ đồ án)

```bash
# Linux / macOS (dùng cổng 15353 để tránh 5353 của mDNS)
export OGK_AGENT_DIR="./agent_data"
python -m agent.service --server http://127.0.0.1:8000 --enroll <MA_8_KY_TU>
python -m agent.service --server http://127.0.0.1:8000 --console --dns-port 15353

# Mở riêng giao diện Tray UI ở cửa sổ khác
python -m agent.tray_ui --data-dir ./agent_data
```

*(Trên Windows PowerShell, thay dòng `export ...` bằng `$env:OGK_AGENT_DIR = ".\agent_data"`.)*

### 5.3. Test lọc gói tin DNS Proxy trực tiếp

Khi Agent đang chạy ở cổng DNS `15353`:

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

### 5.4. Công cụ tính nhanh mã SHA-256 cho file `.exe`

Ngoài nút chọn file `.exe` trực tiếp trên tab *«Ứng dụng & Khung giờ»* của Web Dashboard, có thể chạy CLI hoặc hộp thoại Desktop:

```bash
python -m agent.hash_tool path/to/game.exe          # In thông tin đầy đủ
python -m agent.hash_tool --raw path/to/game.exe    # Chỉ in 64 ký tự hex
python -m agent.hash_tool --json path/to/game.exe   # Xuất JSON
python -m agent.hash_tool --pick                    # Mở hộp thoại chọn file .exe
```

---

## 6. Kiểm thử tự động (Pytest)

Bộ test tự động cô lập hoàn toàn CSDL và khóa ký vào thư mục tạm (`tempfile`), không làm ảnh hưởng `ogk.db`:

```bash
python -m pytest -v tests
```

Kết quả mong đợi: **63/63 PASSED** (bao gồm DNS Proxy nhị phân, `custom_block`/NT6, AppController đa tiến trình & SHA-256, ScreenTime chống chỉnh giờ, trình khởi chạy tự động `agent.start`, IPC Tray 3 tab, WebSocket realtime, thông báo live phụ huynh khi ghép đôi/yêu cầu/bất thường, Windows DNS/Service `OGKService`, công cụ SHA-256 GUI/CLI, cấu hình Docker Compose/Caddy, chống IDOR/CSRF/Brute-force và xuất CSV an toàn).

---

## 7. Biến môi trường cấu hình

| Biến môi trường | Mặc định | Mô tả |
|---|---|---|
| `OGK_DB` | `sqlite:///ogk.db` | Chuỗi kết nối SQLite của Server |
| `OGK_KEY` | `ogk_ed25519.pem` | Đường dẫn khóa riêng Ed25519 ký chính sách |
| `OGK_TZ_HOURS` | `7` | Múi giờ gia đình (UTC+7 cho Việt Nam) |
| `OGK_SECURE` | *(trống)* | Đặt `1` khi chạy sau HTTPS để bật cờ `Secure` cho cookie (và tin `X-Forwarded-For`) |
| `OGK_TRUST_PROXY` | *(trống)* | Đặt `1` khi chạy sau reverse proxy (như Caddy) để đọc IP client thật từ `X-Forwarded-For` |
| `OGK_AGENT_DIR` | `./agent_data` *(khi dùng `agent.start`)* / `%ProgramData%\OpenGuardKids` *(Windows Admin)* | Thư mục lưu `agent.db` cục bộ của Agent |
| `OGK_IPC_TOKEN` | *(tự sinh trong `agent.db`)* | Khóa xác thực IPC thủ công (không cần đặt khi dùng `--data-dir`) |

---

## 8. Giao thức API cho Agent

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
| `GET /healthz` | Healthcheck cho Docker / reverse proxy |

---

## 9. Xử lý sự cố thường gặp khi test

- **`ModuleNotFoundError: No module named 'httpx'`**: Quên kích hoạt `.venv` (chạy `source .venv/bin/activate` trên Linux/macOS hoặc `.\.venv\Scripts\Activate.ps1` trên Windows).
- **`bash: :OGK_AGENT_DIR: command not found`**: Dán nhầm lệnh PowerShell (`$env:...`) vào `bash`. Hãy dùng `python -m agent.start` để không cần đặt biến môi trường này.
- **`400 Bad Request` khi `--enroll`**: Mã ghép đôi chỉ dùng 1 lần và hết hạn sau 10 phút — vào Dashboard → **«Hồ sơ & Độ tuổi»** tạo mã mới.
- **Lỗi `Address already in use` trên cổng `47831` (IPC)**: Đã có tiến trình `agent.service` cũ đang chạy nền. Hãy dùng `python -m agent.start` (tự kết nối lại bản đang chạy) hoặc tắt tiến trình cũ (`pkill -f "agent.service"`).
- **Lỗi `Address already in use` trên cổng `5353` / `PermissionError` cổng `53`**: Cổng `5353` thường bị `avahi-daemon` (mDNS) chiếm; hãy dùng `python -m agent.start` (tự chọn `15353`) hoặc truyền `--dns-port 15353`.
- **Lỗi thiếu `tkinter` trên Linux**: Cài thêm gói `sudo apt install python3-tk` (Ubuntu/Debian) hoặc `sudo pacman -S tk` (Arch), hoặc chạy kèm `--no-gui`.
- **Đăng nhập sai 5 lần bị khóa 15 phút**: Cơ chế chống brute-force; chờ 15 phút hoặc xóa `ogk.db` và seed lại khi test cục bộ.

---

## 10. Tài liệu kỹ thuật trong `docs/`

- `docs/ARCHITECTURE.md`: Kiến trúc chi tiết, luồng dữ liệu, cơ chế đồng bộ đa luồng và sổ theo dõi nợ kỹ thuật.
- `docs/THREATMODEL.md`: Phân tích mối đe dọa STRIDE & checklist OWASP ASVS.
- `docs/PRIVACY.md`: Chính sách tối thiểu hóa dữ liệu (lưu tối đa 90 ngày) & bản giải thích dành cho trẻ em.
