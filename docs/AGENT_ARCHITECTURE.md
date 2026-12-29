# Kiến trúc Chuyên sâu Endpoint Agent (`AGENT_ARCHITECTURE.md`)

Tài liệu này mô tả **riêng kiến trúc nội bộ, mô hình đa luồng, giao thức cục bộ, lược đồ lưu trữ và cơ chế tích hợp hệ điều hành Windows** của **OGK Endpoint Agent** (`agent/` & `scripts/*.ps1`) chạy trên máy tính của trẻ. *(Kiến trúc tổng thể Server–Agent xem tại `docs/ARCHITECTURE.md`).*

---

## 1. Phạm vi & Các chế độ vận hành của Agent

Endpoint Agent chịu trách nhiệm thực thi chính sách trực tiếp trên máy của trẻ ngay cả khi mất kết nối mạng tạm thời, đồng thời đảm bảo **4 cam kết kỹ thuật cứng**:
- **NT1 (Không ẩn mình)**: Bắt buộc đồng thuận lúc ghép đôi (`agreed=True`) và luôn hiển thị trạng thái qua `TrayApp`.
- **NT2 (Tối thiểu hóa dữ liệu tại nguồn)**: DNS Proxy chỉ rút gọn về tên miền cấp hai (`second_level_domain`), không giải mã HTTPS MITM; `AppController` chỉ ghi nhận tên `.exe` và số giây, không chụp màn hình hay ghi phím.
- **NT5 (Đối xứng thông tin)**: Trẻ xem lại chính báo cáo và `audit_log` thay đổi luật của mình ngay trên `TrayApp`.
- **NT6 (An toàn khẩn cấp)**: Các tên miền cứu trợ/giáo dục (`111.gov.vn`, `edu.vn`, `moet.gov.vn`, `chinhphu.vn`...) luôn được mở ở tầng ưu tiên số 1 kể cả khi máy đang khóa.

### Ba chế độ khởi chạy trên máy của trẻ

| Chế độ | Lệnh khởi chạy | Quyền yêu cầu | Đặc điểm sử dụng |
|---|---|---|---|
| **1. Hợp nhất 1 lệnh** *(Khuyên dùng khi test/demo)* | `python -m agent.start` | User thường (hoặc Admin / `--elevate` nếu cần lọc web trình duyệt cổng 53) | Tự chọn `data_dir`, hiện hộp thoại ghép đôi lần đầu, tự nhớ `server_url`, chạy `AgentRunner` trên daemon thread và mở `TrayApp` trên main thread. |
| **2. Dịch vụ Windows chạy ngầm** *(Triển khai thực tế)* | `.\scripts\ogk_service.ps1 -Action install` rồi `start` | **Administrator** (`LocalSystem`) | Đăng ký Windows Service **`OGKService`** tự chạy cùng Windows ở cổng DNS `53`, tự đổi/rollback DNS hệ thống và tự mở `TrayApp` (`--tray-only`) trong phiên đăng nhập của trẻ (`agent/win_session.py`); vỏ service ở `agent/win_service.py`. |
| **3. Tách tiến trình CLI** *(Debug từng thành phần)* | `python -m agent.service --console` + `python -m agent.tray_ui` | Tùy cổng DNS (`15353` user thường, `53` Admin) | Tách riêng cửa sổ log của dịch vụ nền và cửa sổ giao diện Tkinter để quan sát gói tin và kiểm thử độc lập. |

---

## 2. Sơ đồ Kiến trúc Nội bộ & Mô hình Đa luồng của Agent

### 2.1. Sơ đồ khối các phân hệ bên trong máy của trẻ

```mermaid
flowchart TB
    subgraph Launcher["Trình khởi chạy (agent/start.py)"]
        Boot["resolve_data_dir · check_ipc_state\npick_dns_port · Enroll GUI/CLI"]
    end

    subgraph CoreService["Tiến trình Dịch vụ AgentRunner (agent/service.py)"]
        Loop["Main Control Loop\n(Chu kỳ 2s · Persist 10s · Heartbeat 20s)"]
        Tracker["ScreenTimeTracker\n(screen_time.py · time.monotonic + Win32 Idle u32)"]
        AppCtrl["AppController\n(app_controller.py · psutil + Cache SHA-256)"]
        DNS["DNSProxyServer\n(dns_proxy.py · UDP 127.0.0.1 & ::1)"]
        WinDNS["WindowsDNSManager\n(win_dns.py + scripts/windows_dns.ps1)"]
        Net["AgentNetClient\n(net_client.py · REST + Ed25519 Verify + Token Refresh)"]
        WS["WebSocket Listener\n(_ws_thread · asyncio /ws/device)"]
        IPC["Local IPC HTTP Server\n(127.0.0.1:47831 · X-IPC-Token)"]
        AlertBuf["Alert Ring Buffer\n(_alerts · max 20 items)"]
    end

    subgraph Storage["Lưu trữ Cục bộ (agent/local_store.py)"]
        DB[("SQLite WAL\nagent.db\n(kv · policy_cache · event_queue)\nBảo vệ bởi threading.RLock")]
    end

    subgraph UI["Giao diện Minh bạch của Trẻ (agent/tray_ui.py)"]
        Tray["TrayApp (Tkinter 3 Tabs)\nTổng quan · Báo cáo · Nhật ký"]
        LockWin["Fullscreen Lock Overlay\n(-fullscreen -topmost · Nút Xin thêm giờ)"]
    end

    OSProc["Tiến trình Windows\n(psutil · user32.dll)"]
    OSNet["Card mạng & Registry Windows\n(IPv4/IPv6 DNS · Browser DoH Policy)"]

    Boot --> Loop
    Boot --> Tray
    Loop --> Tracker
    Loop --> AppCtrl
    Loop --> Net
    Loop --> AlertBuf
    Tracker --> OSProc
    AppCtrl --> OSProc
    DNS --> AlertBuf
    DNS --> DB
    WinDNS --> OSNet
    Loop --> WinDNS
    WS -->|"Lệnh < 1s & sync_policy"| Loop
    Net <--> DB
    Loop <--> DB
    IPC --> Loop
    IPC --> Net
    Tray <-->|"HTTP loopback (trust_env=False)"| IPC
    Tray --> LockWin
```

### 2.2. Bốn nhóm luồng (Threads) & Cơ chế đồng bộ chống Race Condition

Trong một tiến trình `AgentRunner`, có **4 nhóm luồng chạy song song**:

1. **Luồng điều khiển chính (`run_forever`)**:
   - Mỗi **2 giây**: gọi `ScreenTimeTracker.tick()` đếm thời gian hoạt động, phát hiện chỉnh giờ hệ thống, kiểm tra quota; gọi `AppController.enforce_once()` quét tiến trình qua `psutil`.
   - Mỗi **10 giây**: gọi `_persist_daily_state()` ghi trạng thái ngày xuống `agent.db`.
   - Mỗi **20 giây** *(và ngay ở vòng lặp đầu tiên khi vừa khởi động)*: cắt lát thời lượng app đang mở (`flush_running_apps`), gửi `POST /api/device/heartbeat` kèm `used_today_sec` & `acks`, kiểm tra lệch giờ Server, nhận lệnh dự phòng và xả hàng đợi `flush_events()`.
2. **Nhóm luồng UDP DNS (`DNSProxyServer._serve_sock` + worker `_reply_sock`)**:
   - Mở tối đa 2 luồng lắng nghe UDP trên `127.0.0.1:<port>` (IPv4) và `[::1]:<port>` (IPv6 loopback). Mỗi gói truy vấn đến sinh một daemon thread ngắn hạn phân tích header nhị phân, đối chiếu luật hoặc forward lên `1.1.1.1:53`.
3. **Luồng WebSocket bất đồng bộ (`_ws_thread`)**:
   - Chạy vòng lặp `asyncio` riêng duy trì kết nối `ws://` hoặc `wss://` tới `/ws/device`, ping giữ kết nối mỗi 30s, tự xoay vòng `refresh_token` khi hết hạn `15 phút`, nhận lệnh tức thời (`lock`, `unlock`, `add_time`, `wipe_local`, `sync_policy`) và gửi `{"ack": cmd_id}`.
4. **Nhóm luồng Local IPC (`_ReusableHTTPServer` kế thừa `ThreadingHTTPServer`)**:
   - Chỉ bind trên `127.0.0.1` (cổng mặc định `47831`), kiểm tra hằng định header `X-IPC-Token` và phục vụ `TrayApp` (chạy ở main thread Tkinter khi dùng `agent.start`, hoặc tiến trình riêng khi dùng `OGKService`).

**Hai chốt khóa đồng bộ đa luồng**:
- `AgentRunner._state_lock` (`threading.RLock`): bảo vệ việc thay thế đối tượng `self.policy`, tập khử trùng lặp `self._applied_cmd_ids`, danh sách `self.pending_acks`, trạng thái `self.locked` / `self.extra_min` và bộ đệm `self._alerts`.
- `LocalStore._lock` (`threading.RLock`) + `PRAGMA journal_mode=WAL`: tuần tự hóa mọi thao tác đọc/ghi trên kết nối SQLite `check_same_thread=False`, triệt tiêu hoàn toàn lỗi `sqlite3.OperationalError: database is locked`.

---

## 3. Phân tích Chi tiết Logic từng Phân hệ

### 3.1. Khởi động, Ghép đôi & Cách ly Xung đột IPC (`agent/start.py`)
1. **Chọn thư mục dữ liệu (`resolve_data_dir`)**: Ưu tiên `--data-dir` → biến môi trường `OGK_AGENT_DIR` → `%ProgramData%\OpenGuardKids` (nếu chạy trên Windows có quyền ghi Admin, hoặc đã ghép đôi ở đó: khi ấy xin nâng quyền thay vì tạo thư mục mới) → `./agent_data` tại thư mục hiện tại.
2. **Ghép đôi có đồng thuận (`enroll_device`)**: Bắt buộc `agreed=True`. Sau khi `POST /api/device/enroll` thành công, Agent lưu đồng thời `device_id`, `access_token`, `refresh_token`, khóa công khai `pubkey` (Ed25519), `server_url` và `child_name` vào bảng `kv` của `agent.db`. Từ lần chạy thứ 2 trở đi, cả `agent.start` lẫn `AgentRunner` tự nạp lại `server_url` đã lưu mà không cần truyền tham số `--server`.
3. **Phân biệt 3 trạng thái cổng IPC (`check_ipc_state`)**:
   - Gọi `GET http://127.0.0.1:47831/status` với `httpx.Client(trust_env=False)` (bỏ qua hoàn toàn System Proxy / VPN của Windows).
   - `200 OK` (`"running"`): đúng tiến trình Agent cùng `data_dir` đang chạy → chỉ mở thêm giao diện `TrayApp` nối vào dịch vụ đó.
   - `403 Forbidden` (`"foreign"`): cổng `47831` đang bị giữ bởi một tiến trình cũ khác `ipc_token` (ví dụ sau khi người dùng xóa `agent_data` để ghép đôi lại) → tự động chuyển `ipc_port = 0` để cấp cổng cục bộ mới, tránh tuyệt đối tình trạng `TrayApp` gắn nhầm vào tiến trình cũ bị lỗi `403`.
   - Lỗi kết nối (`"down"`): khởi chạy `AgentRunner` mới trên cổng `47831`.

### 3.2. Bộ đếm thời gian màn hình & Chống gian lận đồng hồ (`agent/screen_time.py`)
- **Đếm giờ bằng `time.monotonic()`**: Chỉ cộng thêm `dt_m = now_m - last_mono` khi máy không khóa (`not locked`) và thời gian không tương tác chuột/phím nhỏ hơn ngưỡng nghỉ `300 giây`.
- **Tính thời gian nghỉ trên Windows (`windows_idle_seconds` & `calc_idle_millis_u32`)**:
  - Gọi Win32 API `user32.GetLastInputInfo` (trả về `dwTime` 32-bit không dấu) và `kernel32.GetTickCount` với `restype = ctypes.c_uint32`.
  - Dùng phép trừ modulo 32-bit không dấu `(int(tick) - int(dwTime)) & 0xFFFFFFFF` để không bị lỗi đảo dấu ở mốc uptime **24.85 ngày** (`0x80000000` ms — rất thường gặp trên laptop Windows 10/11 bật *Fast Startup*) cũng như mốc tràn **49.7 ngày** (`0xFFFFFFFF` ms).
- **Phát hiện chỉnh giờ & Rollover ngày an toàn**:
  - Nếu `abs(dt_wall - dt_mono) > 120s` (hoặc lệch so với `server_time` trong Heartbeat > 120s), phát sự kiện `clock_anomaly`.
  - Chỉ cho phép sang ngày mới (`day_rollover`, reset `used_today_sec = 0`) khi ngày hệ thống tiến lên **và** không có `clock_anomaly` trong chu kỳ đó.
- **Cảnh báo mốc & Ân hạn**: Phát `quota_warning` ở các mốc còn `10p`, `5p`, `1p`; khi chạm `0s` phát `grace_60s` (ân hạn 60 giây để trẻ kịp lưu bài) rồi mới chuyển sang trạng thái `locked` (`_locked_by_quota = True`).
- **Đồng bộ thời gian tổng lên Server**: Mỗi nhịp Heartbeat gửi `used_today_sec` lên `/api/device/heartbeat`; Server upsert bản ghi `screen_time` theo `(device_id, ngày)` để Dashboard phụ huynh hiển thị chính xác thời gian dùng máy ngay cả khi chưa cấu hình danh sách `.exe` riêng lẻ.

### 3.3. Kiểm soát tiến trình & Đếm thời lượng ứng dụng (`agent/app_controller.py`)
- **Nhận diện chống đổi tên file**: Hàm `match_app()` ưu tiên đối chiếu mã băm **SHA-256** trước, tên `.exe` sau. Mã băm được lưu cache trong RAM theo khóa `(exe_path, st_mtime_ns, st_size)` nên mỗi file thực thi chỉ đọc ổ đĩa đúng 1 lần.
- **Kiểm tra đa điều kiện (`check_process`)**: Từ chối và `proc.terminate()` nếu máy đang `locked`, ứng dụng `enabled=False`, ngoài ô cho phép của ma trận lịch tuần `7×48`, vượt hạn mức tổng ngày, ngoài khung giờ nhóm (`study`/`fun`/`game`), hoặc vượt hạn mức phút của nhóm.
- **Chế độ chỉ cho phép (`app_mode = "allowlist"`)**: đóng ứng dụng không có trong danh sách (lý do `not_allowed`), trên Windows. `is_protected_process()` miễn trừ thư mục Windows, tài khoản hệ thống, chính agent và tiến trình không đọc được đường dẫn hoặc chủ sở hữu.
- **Gộp phiên đa tiến trình (`_active_apps`)**: Các ứng dụng hiện đại (Chrome, Discord, Game Launcher) sinh nhiều PID cùng tên `.exe`; `AppController` gom tất cả PID đang chạy theo khóa `exe.lower()`, chỉ cộng `delta` một lần mỗi chu kỳ quét, cắt lát sự kiện `app_stop` mỗi `60 giây` và xả phần dư (`force=True`) khi tắt ứng dụng hoặc dừng Agent.

### 3.4. Pipeline Lọc DNS Nhị phân & Tích hợp Mạng Windows (`dns_proxy.py`, `win_dns.py`, `windows_dns.ps1`)
- **Lắng nghe kép Loopback**: Khi chạy ở `127.0.0.1`, `DNSProxyServer` mở song song UDP IPv4 (`127.0.0.1:<port>`) và UDP IPv6 (`[::1]:<port>`).
- **5 tầng quyết định trong `decide_domain()`**:
  1. Miễn chặn vĩnh viễn **NT6** (`PERMANENT_EXEMPT_DOMAINS`) → `allow`.
  2. Danh sách ngoại lệ phụ huynh duyệt (`policy.exempt`) → `allow`.
  3. Điểm cuối DNS-over-HTTPS công cộng (`DOH_ENDPOINTS`) → `block` (`NXDOMAIN`).
  4. Danh sách chặn thủ công (`policy.custom_block`), danh mục `"block"`, máy đang `locked`, hoặc danh mục `"limit"` khi hết giờ/ngoài giờ nhóm Giải trí (`fun`) → `block` (`NXDOMAIN`).
  5. Ép **SafeSearch / YouTube Restricted Mode** (`policy.safesearch = True`):
     - Với truy vấn `A` (`qtype = 1`): trả gói DNS `NOERROR` trỏ về IP SafeSearch (`216.239.38.120` / `204.79.197.220`).
     - Với truy vấn `AAAA` (`qtype = 28`) hoặc `HTTPS` (`qtype = 65`): trả gói **`NOERROR` rỗng (`ANCOUNT = 0`)** bằng `build_empty_noerror()` để trình duyệt không đi vòng qua IPv6/HTTP3 không lọc mà bắt buộc dùng bản ghi IPv4 SafeSearch.
- **Tích hợp Windows & 4 lớp bảo hiểm Rollback DNS (`scripts/windows_dns.ps1`, `scripts/ogk_service.ps1`)**:
  - Khi chạy với quyền **Administrator** trên cổng `53`: lưu cấu hình DNS IPv4 gốc (phân biệt DHCP vs Static qua Registry `NameServer`) vào `dns_backup.json`, đặt DNS IPv4 = `127.0.0.1` và IPv6 = `::1`, đặt khóa Policy `DnsOverHttpsMode = "off"` cho Chrome/Edge/Brave (kèm cờ `OgkManagedDoh = 1`) để ngăn trình duyệt tự nâng cấp DoH ngầm qua IP, và xóa cache DNS (`Clear-DnsClientCache`).
  - **4 lớp khôi phục tự động**: (1) `try...finally` trong `AgentRunner.run_forever()` + `stop()`, (2) `atexit` trong `WindowsDNSManager`, (3) tiến trình canh ẩn `windows_dns.ps1 -Action watch` chờ agent kết thúc rồi trả DNS nếu agent chưa kịp trả (bấm X, End task), và (4) Windows Service Recovery (`sc.exe failure OGKService ...`): hai lần đầu khởi động lại agent, lần thứ ba tự gọi `windows_dns.ps1 -Action restore` trả về DHCP/DNS gốc và gỡ khóa `OgkManagedDoh` ngay cả khi tiến trình bị kill cứng.

### 3.5. Xác thực Chính sách, Kênh Điều khiển Kép & Màn hình Khóa (`net_client.py`, `service.py`, `tray_ui.py`)
- **Toàn vẹn chính sách**: Mọi bản chính sách tải từ `/api/device/policy` phải qua `verify_policy_signature()` kiểm tra chữ ký **Ed25519** trên chuỗi JSON chuẩn hóa (`sort_keys=True, separators=(",", ":")`) bằng `pubkey` đã ghim lúc ghép đôi trước khi lưu vào `policy_cache`.
- **Xoay vòng Token tự động**: Khi gặp `401 Unauthorized`, `AgentNetClient._req()` tự gọi `/api/device/refresh` đổi cặp `access_token` (15 phút) + `refresh_token` mới rồi thực hiện lại request.
- **Tự mở khóa thông minh**: Lệnh `lock` từ phụ huynh đặt `_locked_by_quota = False` (chỉ mở khi phụ huynh bấm `unlock`); khóa tự động do hết giờ đặt `_locked_by_quota = True` (tự mở ngay khi phụ huynh duyệt `add_time` nâng tổng hạn mức vượt số giây đã dùng).
- **Giao thức Local IPC (`127.0.0.1`) & `TrayApp`**:

| IPC Endpoint | Phương thức | Dữ liệu trả về / Chức năng |
|---|---|---|
| `/status` | `GET` | `used_sec`, `used_min`, `daily_limit_min`, `group_used_min`, `locked`, `lock_reason`, `policy_version`, `queued`, `dns_port`, `dns_system_active`, `alerts` |
| `/report` | `GET` | Báo cáo đối xứng của trẻ từ `/api/device/me/report` (tự fallback số liệu cục bộ khi offline) |
| `/audit` | `GET` | Nhật ký thay đổi luật từ `/api/device/me/audit` |
| `/request` | `POST` | Gửi yêu cầu `more_time`, `unlock` (phụ huynh khóa/ngoài khung giờ), `open_app`, `unblock_domain`; trả thông báo lỗi tiếng Việt chi tiết nếu bị từ chối (`401`/`422`/`429`/mất mạng) |

- **Chuẩn hóa đầu vào & Màn hình khóa toàn màn hình**:
  - `normalize_domain_input()` tự bóc hostname sạch khi trẻ dán cả URL (`https://www.tiktok.com/...` → `www.tiktok.com`); `normalize_exe_input()` tự bóc tên file cuối khi trẻ nhập cả đường dẫn (`C:\Games\game.exe` → `game.exe`).
  - `TrayApp` poll `/status` mỗi **1 giây** với `trust_env=False`. Khi `locked = True`, tự bật cửa sổ `Toplevel` toàn màn hình (`-fullscreen`, `-topmost`, chặn `Alt+F4`/`Escape`/`WM_DELETE_WINDOW`) kèm nút **«Xin thêm giờ»** ngay trên màn hình khóa (và tùy chọn `--os-lock` gọi thêm `LockWorkStation()` của Windows).

---

## 4. Lược đồ Lưu trữ Cục bộ (`agent.db` — SQLite WAL)

| Bảng | Cột chính | Mục đích & Vòng đời |
|---|---|---|
| `kv` | `k TEXT PRIMARY KEY`, `v TEXT` | Lưu `device_id`, `access_token`, `refresh_token`, `pubkey`, `server_url`, `child_name`, `ipc_token`, và JSON `daily_state` (`date`, `used_sec`, `extra_min`, `locked`, `locked_by_quota`, `group_sec`). Khi nhận lệnh `wipe_local`, xóa `daily_state` nhưng giữ nguyên khóa định danh thiết bị. |
| `policy_cache` | `id=1`, `version`, `body`, `sig`, `cached_at` | Lưu bản chính sách hợp lệ mới nhất kèm chữ ký Ed25519 để áp dụng ngay khi khởi động offline (hết hạn sau `7 ngày` theo chế độ `fail-open` / `fail-closed`). |
| `event_queue` | `event_id PRIMARY KEY`, `ts`, `type`, `subject`, `duration_sec`, `policy_id` | Hàng đợi sự kiện *Store-and-Forward* khi mất mạng; xả tối đa 200 bản ghi/lô qua `/api/device/events` và chỉ xóa sau khi Server trả danh sách `acked`. |

---

## 5. Nhật ký Rà soát Logic Thực tế & Điều kiện Quyền hạn trên Windows

Qua kiểm thử thực tế trên máy Windows tách rời (kết nối qua LAN tới Linux Server), các lỗi logic sau đã được xác minh trong code và khắc phục triệt để:

1. **Đồng bộ & hiển thị bộ đếm giờ**:
   - *Nguyên nhân cũ*: Server bỏ qua `used_today_sec` trong Heartbeat và chỉ tính tổng sự kiện `app_stop` của các app nằm trong `policy.apps` (vốn rỗng trên hồ sơ mới); hàm `GetTickCount()` trên Windows chưa ép kiểu `uint32` không dấu; `TrayApp` chỉ hiện phút nguyên nên 60s đầu luôn hiện `0`.
   - *Đã khắc phục*: Upsert `screen_time` trên Server mỗi Heartbeat (20s/lần + gửi ngay lúc khởi động), tính `calc_idle_millis_u32` modulo `2^32`, và hiển thị trực tiếp `MMp SSs` mỗi giây trên `TrayApp`.
2. **Điều kiện bắt buộc để chặn Web trình duyệt trên Windows**:
   - *Nguyên nhân cũ*: Chạy `agent.start` ở quyền User thường chỉ mở được cổng test `15353` (trình duyệt Windows chỉ hỏi cổng `53`); khi chạy Admin cũng chưa tự bật `manage_dns`, chưa chặn đường đi vòng qua **IPv6 DNS** của Router nhà mạng và chế độ **Secure DNS (auto-DoH)** của Chrome/Edge, đồng thời SafeSearch chưa chặn bản ghi `AAAA`/`HTTPS`.
   - *Đã khắc phục*: Tự bật `manage_dns=True` khi chạy quyền Administrator trên cổng `53` (hỗ trợ `python -m agent.start --elevate` tự xin quyền UAC), lắng nghe cả `127.0.0.1:53` & `[::1]:53`, trỏ cả IPv4/IPv6 DNS, tắt auto-DoH trình duyệt qua Policy Registry khi chạy và hiển thị rõ trạng thái bật/tắt lọc web ngay trên `TrayApp`.
3. **Độ tin cậy khi gửi Yêu cầu từ máy trẻ**:
   - *Nguyên nhân cũ*: Trẻ dán URL đầy đủ (`https://...`) hoặc đường dẫn file (`C:\...`) bị regex NT2 trên Server trả `422`; `httpx` cục bộ chưa tắt `trust_env=False` dễ bị System Proxy/VPN can thiệp; xóa `agent_data` khi tiến trình cũ còn sống gây kẹt cổng IPC `403`; `AgentRunner` mặc định gọi `127.0.0.1:8000` nếu không truyền `--server`.
   - *Đã khắc phục*: Thêm `normalize_domain_input` / `normalize_exe_input`, đặt `trust_env=False` cho mọi kết nối IPC `127.0.0.1`, tự cấp cổng IPC mới khi phát hiện cổng cũ khác `ipc_token`, tự nạp `server_url` từ `agent.db`, bọc bắt toàn bộ lỗi mạng và tự reload danh sách khi phụ huynh đang mở tab *«Yêu cầu»*.
