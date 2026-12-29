# Người Bạn Đồng Hành (OpenGuard Kids — OGK)

Hệ thống quản lý, đồng hành và bảo vệ trẻ em trên máy tính theo định hướng **minh bạch, đồng thuận (anti-stalkerware)** và **tối thiểu hóa dữ liệu** (không chụp màn hình, không đọc tin nhắn, không lưu URL đầy đủ).

---

> **Đối chiếu cấu trúc nộp bài của đề:** `/agent` là `agent/` · `/server` là `app/` · `/dashboard` là `app/templates/` · `/tests` là `tests/` · `/docs` là `docs/`.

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
git clone https://github.com/Trangan2k2/MMT_QLTE.git
cd MMT_QLTE
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r agent/requirements.txt
```

**Trên Windows (PowerShell):**
```powershell
git clone https://github.com/Trangan2k2/MMT_QLTE.git
cd MMT_QLTE
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r agent/requirements.txt
```

*(Nếu PowerShell chặn script kích hoạt `.venv`, chạy 1 lần: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.)*

### Bước 2: (Tùy chọn) Tạo dữ liệu mẫu 7 ngày

> Nếu muốn **test sạch từ đầu không dùng dữ liệu giả**, hãy **bỏ qua bước này** và xem thẳng **Mục 3** bên dưới.

```bash
python scripts/seed_demo.py
```

- **Tài khoản mẫu**: `phuhuynh@demo.vn` / `matkhau-demo-123`
- Muốn làm sạch tạo lại: tắt server, xóa `ogk.db*` rồi chạy lại lệnh trên.

### Bước 3: Khởi chạy Server & Dashboard

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Mở trình duyệt tại **`http://localhost:8000`** để đăng nhập (hoặc đăng ký tài khoản phụ huynh mới, mật khẩu ≥ 10 ký tự).

> **Lưu ý bảo mật**: Ở lần chạy đầu, server tự sinh khóa ký số Ed25519 tại `ogk_ed25519.pem` và CSDL tại `ogk.db` (cả hai đã nằm trong `.gitignore`, **không commit** lên Git).

---

## 3. Test sạch từ đầu — Tạo tài khoản & kết nối máy thật (không dùng dữ liệu giả)

Thực hiện lần lượt 4 bước dưới đây để chạy toàn bộ hệ thống với tài khoản thật, hồ sơ bé thật và dữ liệu phát sinh trực tiếp từ máy của bé.

### Bước A: Làm sạch dữ liệu cũ *(chỉ cần nếu trước đó đã chạy `seed_demo.py` hoặc ghép đôi thử)*

Tắt server và agent đang chạy (`Ctrl+C`), sau đó xóa CSDL cục bộ của cả Server lẫn Agent:

- **Linux / macOS:**
  ```bash
  rm -rf ogk.db ogk.db-wal ogk.db-shm agent_data
  ```
- **Windows (PowerShell):**
  ```powershell
  Remove-Item -Force -ErrorAction SilentlyContinue ogk.db*
  Remove-Item -Recurse -Force -ErrorAction SilentlyContinue agent_data
  ```

### Bước B: Tạo tài khoản phụ huynh & hồ sơ bé

1. Khởi chạy Server (ở terminal đã kích hoạt `.venv`):
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
2. Mở trình duyệt tại **`http://localhost:8000`**.
3. Ở khung **«Tạo tài khoản phụ huynh»**: nhập **Email** của bạn + **Mật khẩu** (**ít nhất 10 ký tự**) → bấm **«Tạo tài khoản»**.
4. Tại trang **«Gia đình của bạn»**, ở khung **«Thêm bé»**: nhập **Tên bé** và **Tuổi** (từ `3` đến `17`) → bấm **«Thêm bé»**. Hệ thống tự tạo hồ sơ kèm chính sách mặc định ký số **Ed25519** theo độ tuổi.

### Bước C: Lấy mã ghép đôi & kết nối máy của bé

1. Trên Dashboard phụ huynh, chọn tab **«Hồ sơ & Độ tuổi»** → bấm **«Tạo mã ghép đôi»** để nhận mã **8 ký tự** (dùng 1 lần, có hiệu lực **10 phút**).
2. Trên máy của bé (mở terminal đã kích hoạt `.venv`), chạy đúng 1 lệnh:
   ```bash
   python -m agent.start
   ```
3. Trên cửa sổ **«Ghép đôi lần đầu»**, điền thông tin:
   - **Địa chỉ Server**: giữ `http://127.0.0.1:8000` nếu test trên cùng máy; hoặc nhập `http://<IP_LAN_CUA_SERVER>:8000` nếu chạy trên máy khác trong cùng mạng LAN/Wi-Fi *(nhớ mở cổng TCP `8000` trên Firewall máy Server nếu kết nối qua LAN)*.
   - **Tên máy**: giữ mặc định hoặc đặt tên dễ nhớ (ví dụ `Laptop-Be-An`).
   - **Mã ghép đôi 8 ký tự**: nhập mã vừa lấy ở bước 1.
   - **Tick ô đồng ý** *(nguyên tắc minh bạch NT1)* → bấm **«Ghép đôi & Bắt đầu»**.
4. Dashboard phụ huynh sẽ tự hiện thanh thông báo **«Ghép đôi thành công»**. Mở tab **«Điều khiển từ xa»** sẽ thấy thiết bị ở trạng thái **`online`**.

### Bước D: Kiểm tra nhanh với dữ liệu thật

- **Thêm ứng dụng cần quản lý**: vào tab **«Ứng dụng & Khung giờ»**, bấm chọn file **`.exe`** (hệ thống tự tính mã **SHA-256** ngay trên trình duyệt, không upload file lên server) rồi lưu.
- **Kiểm tra điều khiển realtime (`< 1s`)**: vào tab **«Điều khiển từ xa»**, bấm **«Khóa máy ngay»** → cửa sổ *Máy của em* đổi ngay sang **`ĐANG KHÓA MÁY`**; bấm **«Mở khóa»** để mở lại.
- **Kiểm tra đối thoại 2 chiều**: trên cửa sổ *Máy của em*, bấm **«Xin thêm giờ»** → trên Dashboard phụ huynh sẽ hiện thông báo nổi, vào tab **«Yêu cầu»** bấm **«Duyệt»**.
- **Chỉ cho phép ứng dụng trong danh sách**: cũng ở tab này, bấm bật chế độ thì agent đóng mọi ứng dụng của trẻ chưa có trong danh sách. Chương trình của Windows, tiến trình hệ thống và Người Bạn Đồng Hành luôn được chạy. Hãy thêm trình duyệt và ứng dụng học tập trước khi bật.
- **Xem dữ liệu sử dụng thật**: mở tab **«Báo cáo»** (hoặc tab *«Báo cáo của em»* trên Tray UI) — dữ liệu sẽ tự tăng lên sau mỗi kỳ gửi sự kiện của Agent (cắt lát mỗi 60s hoặc khi tắt ứng dụng/đóng Agent).

---

## 4. Chạy trên máy của bé — Tự động 1 lệnh duy nhất *(Chi tiết & các cờ tùy chọn)*

**Cách nhanh nhất trên Windows** (cần Git for Windows và Python 3.11+): mở Git Bash trong thư mục dự án rồi chạy:

```bash
./agent_setup.sh
```

Script tự lấy code mới, tạo `.venv` và cài thư viện khi cần, dừng bản agent cũ rồi mở bản mới. Ghép đôi được giữ nguyên. Nếu `OGKService` đang chạy thì script khởi động lại service. Các cờ hay dùng: `--new` (ghép đôi lại từ đầu), `--branch <tên>` (chuyển nhánh), `--no-update` (không lấy code mới), `--server <địa chỉ>`.

**Chạy thủ công từng bước:**

Mở **1 terminal mới** (đã kích hoạt `.venv` như Bước 1), rồi chạy đúng 1 lệnh:

```bash
python -m agent.start
```

Trình khởi chạy **`agent.start`** sẽ tự động làm toàn bộ thay cho bạn:
1. Tự chọn thư mục dữ liệu cục bộ (`./agent_data` khi chạy user thường — không cần gõ `export OGK_AGENT_DIR` hay `$env:OGK_AGENT_DIR`).
2. **Lần đầu chưa ghép đôi**: tự mở cửa sổ nhập **Địa chỉ Server**, **Tên máy**, **Mã ghép đôi 8 ký tự** (lấy ở tab *«Hồ sơ & Độ tuổi»* trên Dashboard) kèm ô **tick đồng ý** (nguyên tắc minh bạch NT1). Trên Dashboard phụ huynh sẽ tự hiện thông báo ngay khi ghép đôi thành công.
3. Tự nhớ địa chỉ Server trong `agent.db` cho các lần mở sau.
4. Tự chọn cổng DNS trống (`53` nếu có quyền Admin/root, ngược lại tự chọn `15353` / `15354` / `15355` để tránh cổng `5353` của mDNS). **Trên Windows, `python -m agent.start` sẽ tự xin quyền Administrator (UAC) để mở DNS cổng `53`, tắt DoH/QUIC trên trình duyệt và bật lọc web ngay** (dùng `--no-elevate` nếu chỉ muốn chạy thử không đổi DNS hệ thống).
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
# Ghép đôi trước bằng python -m agent.start (quyền Administrator), đóng lại, rồi cài service
# Service tự khởi động lại khi bị tắt và tự mở giao diện của trẻ khi có người đăng nhập
.\scripts\ogk_service.ps1 -Action install

# Khởi động / kiểm tra trạng thái / dừng / gỡ cài đặt
.\scripts\ogk_service.ps1 -Action start
.\scripts\ogk_service.ps1 -Action status
.\scripts\ogk_service.ps1 -Action stop
.\scripts\ogk_service.ps1 -Action uninstall
```

**Gỡ cài đặt cần mật khẩu phụ huynh.** Lệnh `uninstall` hỏi email và mật khẩu của phụ huynh sở hữu hồ sơ, máy chủ kiểm tra và ghi nhật ký, sau đó service mới bị gỡ. Máy phải đang kết nối được tới máy chủ. Thiết bị đã bị phụ huynh «Thu hồi» trên dashboard thì gỡ được mà không cần mật khẩu. Nếu máy chủ không còn nữa, người có quyền quản trị Windows gỡ thủ công:

```powershell
.\scripts\ogk_service.ps1 -Action stop      # dừng và trả DNS về như cũ
sc.exe delete OGKService
```

*(Khi service chạy ở cổng `53`, `scripts/windows_dns.ps1` tự sao lưu DNS IPv4 cũ rồi trỏ về `127.0.0.1`, và tự khôi phục về DNS gốc/DHCP khi dừng, gỡ cài đặt hoặc gặp sự cố.)*

---

### Tạm nghỉ và nhắc nghỉ mắt

- **Tạm nghỉ của phụ huynh**: tab «Điều khiển từ xa» → «Tạm nghỉ 2 giờ». Agent ngừng giới hạn giờ, chặn ứng dụng, lọc web và ghi nhận hoạt động, rồi tự áp dụng lại luật. Riêng các điểm cuối DNS-over-HTTPS vẫn bị chặn. Bấm «Kết thúc tạm nghỉ» hoặc «Khóa máy ngay» để kết thúc sớm.
- **Nhắc nghỉ mắt 20-20-20**: tab «Ứng dụng & Khung giờ». Mặc định bật cho trẻ từ 11 tuổi trở xuống. Hồ sơ tạo từ bản cũ phải tự bật.

---

## 5. Demo nhanh 2 vai trò chỉ bằng trình duyệt (không cần máy thứ 2)

Phù hợp để kiểm tra nhanh toàn bộ nghiệp vụ mà không cần mở Agent hay cài `tkinter`:

1. **Cửa sổ 1 (Phụ huynh)** — `http://localhost:8000`:
   - Thêm/bật-tắt/xóa ứng dụng hoặc chọn file **`.exe`** để tự tính **SHA-256** ngay trên trình duyệt ở tab **«Ứng dụng & Khung giờ»** (hỗ trợ cả HTTP LAN nhờ fallback SHA-256 thuần JS).
   - Chỉnh bộ lọc danh mục, danh sách miễn trừ (`exempt`) và chặn thủ công (`custom_block`) ở tab **«Lọc web»**.
   - Lấy mã ghép đôi 8 ký tự ở tab **«Hồ sơ & Độ tuổi»**.
2. **Cửa sổ 2 (Ẩn danh — Vai trò Trẻ)** — `http://localhost:8000/kid`:
   - Nhập mã 8 ký tự, **tick đồng ý**, rồi thử gửi yêu cầu **Xin thêm giờ / Xin mở ứng dụng / Báo chặn nhầm** hoặc mô phỏng dùng ứng dụng.
3. Quay lại cửa sổ Phụ huynh để duyệt yêu cầu, khóa/mở khóa, cộng giờ, đổi tên/thu hồi thiết bị và tải báo cáo **CSV**. Trang `/kid` tự cập nhật sau vài giây.

---

## 6. Chế độ nâng cao & Triển khai HTTPS

### 6.1. Chạy Docker Compose + Caddy HTTPS (Khuyến nghị khi triển khai thật)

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

### 6.1b. Cha mẹ kết nối từ mọi nơi (4G, cơ quan...) — `host_public.sh`

Chạy trên máy đặt Server (Linux). Script mở Server ra Internet qua **HTTPS** bằng tunnel đi ra ngoài nên **không cần mở cổng modem hay IP tĩnh**, chạy được cả sau CGNAT:

```bash
# Khuyến nghị: Tailscale Funnel, địa chỉ cố định https://<tên-máy>.<tailnet>.ts.net
sudo tailscale up
sudo tailscale set --operator=$USER      # chỉ cần 1 lần
./host_public.sh

# Demo nhanh không cần tài khoản (cần cài cloudflared; địa chỉ ĐỔI mỗi lần chạy)
./host_public.sh --cloudflare

# Đã có tên miền/tunnel riêng trỏ về 127.0.0.1:8000
./host_public.sh --url https://ogk.example.com
```

- **Cha mẹ** chỉ cần mở địa chỉ `https://...` đó trên điện thoại rồi đăng nhập, không phải cài gì thêm.
- **Máy của bé** cũng phải dùng địa chỉ này thì mới nhận lệnh khi ra khỏi nhà. Máy đã ghép đôi chỉ cần chạy 1 lần (tự nhớ, không phải ghép đôi lại nếu vẫn là cùng CSDL và khóa ký của Server):
  ```bash
  python -m agent.start --server https://<địa-chỉ-công-khai>
  ```
- Lần đầu script hỏi email + mật khẩu ngay trên terminal để tạo tài khoản phụ huynh. **Đăng ký trên web bị khóa** (`OGK_REGISTER=closed`); thêm tài khoản khác bằng `python scripts/create_parent.py`.
- Khác với `host_setup.sh` (xóa sạch CSDL mỗi lần chạy để test), `host_public.sh` **giữ nguyên** tài khoản và ghép đôi. **Không** chạy `host_setup.sh` trên máy đang dùng thật.
- Máy đặt Server phải bật và có mạng; tắt máy thì cha mẹ không truy cập được, còn máy bé vẫn áp luật đã lưu.

### 6.2. Chạy riêng từng thành phần bằng CLI (phục vụ debug/bảo vệ đồ án)

```bash
# Linux / macOS (dùng cổng 15353 để tránh 5353 của mDNS)
export OGK_AGENT_DIR="./agent_data"
python -m agent.service --server http://127.0.0.1:8000 --enroll <MA_8_KY_TU>
python -m agent.service --server http://127.0.0.1:8000 --console --dns-port 15353

# Mở riêng giao diện Tray UI ở cửa sổ khác
python -m agent.tray_ui --data-dir ./agent_data
```

*(Trên Windows PowerShell, thay dòng `export ...` bằng `$env:OGK_AGENT_DIR = ".\agent_data"`.)*

### 6.3. Test lọc gói tin DNS Proxy trực tiếp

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

### 6.4. Công cụ tính nhanh mã SHA-256 cho file `.exe`

Ngoài nút chọn file `.exe` trực tiếp trên tab *«Ứng dụng & Khung giờ»* của Web Dashboard, có thể chạy CLI hoặc hộp thoại Desktop:

```bash
python -m agent.hash_tool path/to/game.exe          # In thông tin đầy đủ
python -m agent.hash_tool --raw path/to/game.exe    # Chỉ in 64 ký tự hex
python -m agent.hash_tool --json path/to/game.exe   # Xuất JSON
python -m agent.hash_tool --pick                    # Mở hộp thoại chọn file .exe
```

### 6.5. HTTPS trong mạng LAN và ghim chứng chỉ (không cần Docker)

```bash
# Trên máy chủ: tạo CA phòng lab và chứng chỉ cho đúng IP của máy chủ
python scripts/make_lab_cert.py 192.168.1.10 localhost
# Đặt OGK_SECURE=1 (PowerShell: $env:OGK_SECURE="1") rồi chạy
uvicorn app.main:app --host 0.0.0.0 --port 8443 --ssl-certfile certs/server.pem --ssl-keyfile certs/server_key.pem

# Trên máy của trẻ: chép certs/ca.pem sang, agent chỉ chấp nhận máy chủ có chứng chỉ do CA này ký
python -m agent.start --server https://192.168.1.10:8443 --ca-file ca.pem
```

CA chỉ được ghim cho đúng máy chủ đó. Khi chuyển sang địa chỉ công khai (`host_public.sh`), agent dùng kho CA công khai như bình thường.

### 6.6. Tài khoản quản trị

`python scripts/create_admin.py admin@example.com` tạo tài khoản vai trò `admin`. Vai trò này xem số liệu vận hành và mở khóa tài khoản tại `/admin`, không xem được dữ liệu của trẻ.

### 6.7. Đo số liệu cho phụ lục kỹ thuật

Chạy trên máy của trẻ khi agent đang bật, trong khung 06:00–21:00 vì ngoài giờ nhóm Giải trí bị chặn theo luật mặc định:

```bash
python scripts/bench.py domains                  # bộ 60 tên miền (tests/data_domains.csv)
python scripts/bench.py dns --direct 1.1.1.1     # DNS p50/p95, có và không có agent
python scripts/bench.py resource --seconds 60    # CPU, RAM
python scripts/bench.py policy --server http://IP:8000 --email phuhuynh@demo.vn --child 1
```

---

## 7. Kiểm thử tự động (Pytest)

Bộ test tự động cô lập hoàn toàn CSDL và khóa ký vào thư mục tạm (`tempfile`), không làm ảnh hưởng `ogk.db`:

```bash
python -m pytest -v tests
```

Kết quả mong đợi: **227/227 PASSED trên Linux** (cần `node` để chạy test SHA-256 bằng JavaScript; bao gồm chống tua đồng hồ, biểu tượng khay, TLS ghim CA, mã hóa dữ liệu, vai trò admin, bộ 60 tên miền, DNS Proxy nhị phân, `custom_block`/NT6, AppController đa tiến trình & SHA-256, ScreenTime chống chỉnh giờ, trình khởi chạy tự động `agent.start`, IPC Tray 3 tab, WebSocket realtime, thông báo live phụ huynh khi ghép đôi/yêu cầu/bất thường, Windows DNS/Service `OGKService`, công cụ SHA-256 GUI/CLI, cấu hình Docker Compose/Caddy, chống IDOR/CSRF/Brute-force và xuất CSV an toàn).

---

## 8. Biến môi trường cấu hình

| Biến môi trường | Mặc định | Mô tả |
|---|---|---|
| `OGK_DB` | `sqlite:///ogk.db` | Chuỗi kết nối SQLite của Server |
| `OGK_KEY` | `ogk_ed25519.pem` | Đường dẫn khóa riêng Ed25519 ký chính sách |
| `OGK_DATA_KEY` | *(tự sinh tệp `ogk_data.key`)* | Khóa AES-256 (32 byte, base64) mã hóa tên trẻ và lời nhắn; mất khóa thì không đọc lại được |
| `OGK_TZ_HOURS` | `7` | Múi giờ gia đình (UTC+7 cho Việt Nam) |
| `OGK_SECURE` | *(trống)* | Đặt `1` khi chạy sau HTTPS để bật cờ `Secure` cho cookie (và tin `X-Forwarded-For`) |
| `OGK_TRUST_PROXY` | *(trống)* | Đặt `1` khi chạy sau reverse proxy (như Caddy) để đọc IP client thật từ `X-Forwarded-For` |
| `OGK_REGISTER` | `open` | Đặt `closed` để khóa đăng ký tài khoản trên web (bắt buộc khi mở ra Internet) |
| `OGK_PUBLIC_URL` | *(trống)* | Địa chỉ công khai hiển thị ở mục ghép đôi; bỏ trống thì lấy theo địa chỉ đang truy cập |
| `OGK_AGENT_DIR` | `./agent_data` *(khi dùng `agent.start`)* / `%ProgramData%\OpenGuardKids` *(Windows Admin)* | Thư mục lưu `agent.db` cục bộ của Agent |
| `OGK_IPC_TOKEN` | *(tự sinh trong `agent.db`)* | Khóa xác thực IPC thủ công (không cần đặt khi dùng `--data-dir`) |

---

## 9. Giao thức API cho Agent

| Endpoint | Chức năng |
|---|---|
| `POST /api/device/enroll` | Ghép đôi bằng mã 8 ký tự dùng 1 lần, cấp Access Token (15 phút), Refresh Token và khóa công khai Ed25519 |
| `POST /api/device/refresh` | Xoay vòng cặp Access Token & Refresh Token khi hết hạn |
| `POST /api/device/heartbeat` | Định kỳ mỗi 20 giây (đề yêu cầu tối đa 60 giây): đồng bộ phiên bản luật, kiểm tra lệch giờ hệ thống, nhận lệnh dự phòng & gửi `acks` |
| `GET /api/device/policy` | Tải chính sách JSON chuẩn hóa kèm chữ ký số **Ed25519** |
| `POST /api/device/events` | Gửi lô tối đa 200 sự kiện (idempotent theo `event_id`; từ chối URL đầy đủ theo NT2) |
| `POST /api/device/requests` | Bé gửi yêu cầu `more_time`, `unlock`, `open_app`, hoặc `unblock_domain` |
| `GET /api/device/me/report`, `/me/audit` | Bé xem lại đúng báo cáo thời lượng và nhật ký thay đổi luật của mình (NT5) |
| `WS /ws/device` | Đẩy tức thời (`< 1s`) lệnh `lock`, `unlock`, `add_time`, `sub_time`, `pause`, `resume`, `wipe_local` và tín hiệu `sync_policy` |
| `POST /api/device/uninstall`, `/uninstall/done` | Kiểm tra mật khẩu phụ huynh, cấp phiếu dùng một lần (10 phút), rồi ghi sự kiện gỡ và thu hồi token |
| `GET /healthz` | Healthcheck cho Docker / reverse proxy |

---

## 10. Xử lý sự cố thường gặp khi test

- **`ModuleNotFoundError: No module named 'httpx'`**: Quên kích hoạt `.venv` (chạy `source .venv/bin/activate` trên Linux/macOS hoặc `.\.venv\Scripts\Activate.ps1` trên Windows).
- **`bash: :OGK_AGENT_DIR: command not found`**: Dán nhầm lệnh PowerShell (`$env:...`) vào `bash`. Hãy dùng `python -m agent.start` để không cần đặt biến môi trường này.
- **`400 Bad Request` khi `--enroll`**: Mã ghép đôi chỉ dùng 1 lần và hết hạn sau 10 phút — vào Dashboard → **«Hồ sơ & Độ tuổi»** tạo mã mới.
- **Lỗi `Address already in use` trên cổng `47831` (IPC)**: Đã có tiến trình `agent.service` cũ đang chạy nền. Hãy dùng `python -m agent.start` (tự kết nối lại bản đang chạy) hoặc tắt tiến trình cũ (`pkill -f "agent.service"`).
- **Lỗi `Address already in use` trên cổng `5353` / `PermissionError` cổng `53`**: Cổng `5353` thường bị `avahi-daemon` (mDNS) chiếm; hãy dùng `python -m agent.start` (tự chọn `15353`) hoặc truyền `--dns-port 15353`.
- **Lỗi thiếu `tkinter` trên Linux**: Cài thêm gói `sudo apt install python3-tk` (Ubuntu/Debian) hoặc `sudo pacman -S tk` (Arch), hoặc chạy kèm `--no-gui`.
- **Trang nhóm «Hạn chế» bị chặn dù không chọn «Chặn»**: «Hạn chế» chỉ mở trong khung giờ/hạn mức của nhóm Giải trí (mặc định 06:00–21:00). Test ban đêm thì đổi khung giờ nhóm hoặc chọn «Cho phép».
- **Đã chặn nhưng tab đang mở vẫn chạy**: kết nối cũ của trình duyệt còn sống; đóng tab/trình duyệt rồi mở lại. Trình duyệt đang chạy lúc bật Agent lần đầu cần khởi động lại để nhận chính sách tắt DoH.
- **Đăng nhập sai 5 lần bị khóa 15 phút**: Cơ chế chống brute-force; chờ 15 phút hoặc xóa `ogk.db` và seed lại khi test cục bộ.

---

## 11. Tài liệu kỹ thuật trong `docs/`

- `docs/ARCHITECTURE.md`: Kiến trúc tổng thể Server–Agent, luồng dữ liệu và sổ theo dõi nợ kỹ thuật.
- `docs/AGENT_ARCHITECTURE.md`: Kiến trúc chuyên sâu riêng cho Endpoint Agent trên máy của trẻ (đa luồng, IPC, DNS nhị phân IPv4/IPv6, đếm giờ, lưu trữ `agent.db` và tích hợp Windows).
- `docs/THREATMODEL.md`: Phân tích mối đe dọa STRIDE & checklist OWASP ASVS.
- `docs/BaoCao_DayDu.pdf` (`.docx`): **báo cáo đầy đủ, bản chính thức**, gồm báo cáo chính, kiểm thử, kỹ thuật mạng M1–M6 và các phụ lục.
- `docs/BaoCao.docx`, `docs/BaoCaoKyThuatMang.pdf`: hai phần tách từ bản đầy đủ theo tên tệp đề yêu cầu (báo cáo chính; kiểm thử và M1–M6).
- `docs/PRIVACY.md`: Chính sách tối thiểu hóa dữ liệu (lưu tối đa 90 ngày) & bản giải thích dành cho trẻ em.
