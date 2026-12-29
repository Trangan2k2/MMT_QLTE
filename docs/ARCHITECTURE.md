# Kiến trúc Hệ thống & Kiểm soát Nợ Kỹ thuật (ARCHITECTURE.md)

Tài liệu này tóm tắt toàn bộ thiết kế kỹ thuật, luồng dữ liệu, cơ chế đồng bộ và danh mục giới hạn kỹ thuật của đồ án **Người Bạn Đồng Hành (OpenGuard Kids — OGK)** để phục vụ bảo trì mã nguồn và bảo vệ đồ án.

---

## 1. Sơ đồ kiến trúc tổng thể

```mermaid
flowchart LR
    subgraph ParentSide["Phía Phụ huynh"]
        PBrowser["Trình duyệt Phụ huynh"]
    end

    subgraph Server["Backend Server (FastAPI · app/)"]
        WebUI["SSR Dashboard & /kid\n(Jinja2 + Session + CSRF)"]
        DevAPI["REST API Thiết bị\n(/api/device/*)"]
        WSHub["WebSocket Hub\n(/ws/device · live dict)"]
        Signer["Bộ ký chính sách\n(Ed25519 Private Key)"]
        SrvDB[("SQLite WAL\nogk.db")]
    end

    subgraph ChildMachine["Máy của Trẻ (Windows 10/11 · agent/)"]
        Runner["AgentRunner\n(service.py)"]
        DNS["DNSProxyServer\n(UDP 127.0.0.1:53)"]
        AppCtrl["AppController\n(psutil + SHA-256)"]
        Timer["ScreenTimeTracker\n(time.monotonic + Idle API)"]
        IPC["Local IPC HTTP\n(127.0.0.1:47831 + X-IPC-Token)"]
        LocalDB[("SQLite WAL\nagent.db")]
        Tray["Giao diện Minh bạch\n(tray_ui.py · Tkinter)"]
    end

    Upstream["Upstream DNS\n(1.1.1.1:53)"]

    PBrowser <-->|"HTTPS Cookie + CSRF"| WebUI
    WebUI --> Signer
    WebUI <--> SrvDB
    WebUI -->|"Push sync_policy / cmd"| WSHub
    DevAPI <--> SrvDB

    Runner <-->|"Bearer Token (15m + Refresh)"| DevAPI
    WSHub <-->|"Lệnh & sync_policy (< 1s)"| Runner
    Runner <--> LocalDB
    Runner --> DNS
    Runner --> AppCtrl
    Runner --> Timer
    Runner --- IPC
    Tray <-->|"GET /status · POST /request"| IPC
    DNS <-->|"Forward domain hợp lệ"| Upstream
```

---

## 2. Bản đồ Module & Trách nhiệm

| Tệp mã nguồn | Vai trò chính |
|---|---|
| `app/models.py` | Định nghĩa 10 bảng SQLAlchemy (`parents`, `sessions`, `children`, `devices`, `enroll_codes`, `policies`, `events`, `requests`, `commands`, `audit_log`) trên SQLite chế độ `WAL` + `foreign_keys=ON`. |
| `app/main.py` | Toàn bộ logic Server: xác thực phụ huynh (`scrypt` + khóa tạm khi sai 5 lần + CSRF), chống IDOR (`own_child`), ký chính sách **Ed25519**, REST API cho Agent, kênh đẩy **WebSocket**, tác vụ nền dọn sự kiện > 90 ngày, và giao diện web mô phỏng `/kid`. |
| `agent/config.py` | Hằng số hệ thống, danh sách tên miền miễn chặn vĩnh viễn **NT6** (`111.gov.vn`, `edu.vn`, `moet.gov.vn`...), danh sách điểm cuối **DoH** cần chặn, bảng ánh xạ **SafeSearch**, và hàm rút gọn tên miền cấp hai (`second_level_domain`). |
| `agent/local_store.py` | Kho lưu trữ SQLite cục bộ (`agent.db`) có khóa đồng bộ đa luồng `threading.RLock`: bảng `kv` (token, khóa IPC, trạng thái thời gian dùng trong ngày `daily_state`), `policy_cache` và hàng đợi sự kiện offline `event_queue`. |
| `agent/net_client.py` | Giao tiếp HTTP với Server, tự động xoay vòng `refresh_token` khi gặp mã `401`, xác thực chữ ký **Ed25519** trên JSON chuẩn hóa trước khi lưu chính sách, và kiểm tra hết hạn chính sách offline (7 ngày, `fail-open`/`fail-closed`). |
| `agent/dns_proxy.py` | Máy chủ UDP DNS cục bộ phân tích gói tin nhị phân DNS, phân loại > 200 tên miền (`domains_catalog.json`), chặn DoH, áp dụng luật `block`/`limit`/khóa máy bằng `NXDOMAIN`, và ép IP `SafeSearch`. |
| `agent/app_controller.py` | Quét tiến trình qua `psutil`, nhận diện ứng dụng ưu tiên theo mã băm **SHA-256** (có cache theo `(path, mtime_ns, size)`), kiểm tra ma trận lịch `7×48` & hạn mức ngày/nhóm, tắt tiến trình vi phạm và đếm thời lượng `app_stop` (gộp đa tiến trình theo tên `.exe`). |
| `agent/screen_time.py` | Đếm thời gian hoạt động bằng đồng hồ đơn điệu `time.monotonic()`, tạm dừng khi máy nghỉ > 300s (`GetLastInputInfo`), phát cảnh báo mốc `10p/5p/1p` + 60s ân hạn, phát hiện chỉnh giờ hệ thống (`clock_anomaly`) và tự reset khi qua ngày mới hợp lệ. |
| `agent/service.py` | Hợp nhất toàn bộ các thành phần trong `AgentRunner` (chạy dưới dạng `--console`, hoặc qua Windows Service `OGKService` ở `win_service.py`), quản lý luồng WebSocket, vòng lặp kiểm soát 2 giây, heartbeat 20 giây và máy chủ IPC cục bộ. |
| `agent/tray_ui.py` | Cửa sổ minh bạch `tkinter` dành cho trẻ: tự động đọc `ipc_token` từ `agent.db`, hiển thị thời lượng đã dùng / trạng thái khóa và cho phép gửi 4 loại yêu cầu (`more_time`, `unlock`, `open_app`, `unblock_domain`). |

---

## 3. Các cơ chế kỹ thuật trọng tâm

### 3.1. Xác thực & Toàn vẹn Chính sách
1. **Ghép đôi 1 lần**: Mã ghép đôi 8 ký tự chỉ lưu bản băm `SHA-256` trong `enroll_codes`, hết hạn sau 10 phút và đánh dấu `used=True` ngay khi dùng.
2. **Xoay vòng Token ngắn hạn**: Thiết bị thật nhận `access_token` có hạn **15 phút** kèm `refresh_token`. Khi hết hạn, `AgentNetClient._req()` tự gọi `/api/device/refresh` để cấp cặp token mới (cả hai đều chỉ lưu hash `SHA-256` trên DB).
3. **Ký số Ed25519**: Chính sách được chuẩn hóa bằng `json.dumps(..., sort_keys=True, separators=(",", ":"))` rồi ký bằng khóa riêng `Ed25519`. Agent luôn kiểm tra `verify_policy_signature()` bằng `pubkey` đã ghim lúc ghép đôi trước khi áp dụng.

### 3.2. Kênh Điều khiển Kép (WebSocket Realtime + Heartbeat Dự phòng)
- **Đường nhanh (`WS /ws/device`, độ trễ `< 1s`)**: Mọi thao tác đổi chính sách (`mutate`), duyệt yêu cầu (`answer`), xóa dữ liệu (`wipe`) hoặc gửi lệnh từ xa (`command`) trên Dashboard đều đẩy JSON ngay lập tức xuống kết nối WebSocket đang mở:
  - `{"type": "sync_policy", "version": v}` → Agent gọi `sync_policy_now()` tải và xác thực chính sách mới ngay.
  - `{"cmd_id": id, "type": "lock"|"unlock"|"add_time"|"sub_time"|"pause"|"resume"|"wipe_local", "minutes": m}` → Agent thực thi và gửi trả `{"ack": id}`.
- **Đường tin cậy (`POST /api/device/heartbeat`, mỗi `60s`)**: Nếu máy trẻ mất mạng hoặc rớt WebSocket, lệnh vẫn nằm ở trạng thái `pending` trong bảng `commands` và được giao lại ở lần heartbeat kế tiếp.
- **Khử trùng lặp (`_applied_cmd_ids`)**: `AgentRunner` lưu tập các `cmd_id` đã thực thi để nếu một lệnh vừa đến qua WebSocket vừa xuất hiện trong gói Heartbeat giao thoa thì không bao giờ bị cộng giờ hai lần.
- **Tự mở khóa thông minh khi cộng giờ**: Phân biệt rõ khóa cưỡng bức bởi phụ huynh (`_locked_by_quota = False`) và khóa tự động do hết hạn mức ngày (`_locked_by_quota = True`). Khi phụ huynh duyệt cộng thêm giờ nâng tổng hạn mức vượt thời gian đã dùng, máy đang khóa do hết quota sẽ tự mở khóa ngay.

### 3.3. Thứ tự ưu tiên quyết định tại DNS Proxy (`decide_domain`)
Mỗi gói truy vấn DNS đi qua đúng 5 tầng ưu tiên từ cao xuống thấp:
1. **Miễn chặn vĩnh viễn (NT6)**: Cổng khẩn cấp & giáo dục (`111.gov.vn`, `edu.vn`, `moet.gov.vn`, `chinhphu.vn`...) → **Luôn mở**, kể cả khi máy đang bị khóa.
2. **Danh sách miễn trừ của phụ huynh (`policy.exempt`)**: Bao gồm các trang phụ huynh đã bấm duyệt mở chặn → **Luôn mở**, kèm CDN đi theo (`COMPANION_DOMAINS`) trừ khi CDN đó bị chặn thủ công. Riêng host của máy chủ OGK luôn được phân giải trước mọi luật để máy đang khóa vẫn nhận được lệnh mở khóa.
3. **Chống vượt rào DoH (`DOH_ENDPOINTS`)**: `dns.google`, `cloudflare-dns.com`... → **Luôn chặn (`NXDOMAIN`)**.
4. **Kiểm tra danh mục & trạng thái thời gian thực (`runtime_state`)**:
   - Danh mục có luật `"block"` → **Chặn**.
   - Máy đang bị `locked` → **Chặn** mọi tên miền ngoài danh sách miễn trừ ở tầng 1 & 2.
   - Danh mục có luật `"limit"` và máy đã hết hạn mức ngày hoặc ngoài khung giờ / hết hạn mức nhóm **Giải trí (`fun`)** → **Chặn**.
> Tệp `hosts` của Windows chỉ được ghi khi proxy không điều khiển được DNS hệ thống. Windows tra `hosts` trước DNS nên ghi cả hai sẽ làm mất thông báo lý do chặn (NT4) và thiếu số liệu báo cáo.

5. **Ép SafeSearch / Restricted Mode**: Trả bản ghi `A` về IP an toàn của Google, Bing, YouTube nếu `safesearch = True`; ngược lại chuyển tiếp gói tin lên `Upstream DNS`.

### 3.4. An toàn đa luồng (Thread-Safety) trên Agent
`AgentRunner` vận hành đồng thời **4 nhóm luồng**:
1. Luồng chính (`run_forever`): đếm giờ, quét tiến trình mỗi 2s, lưu trạng thái mỗi 10s, gửi heartbeat mỗi 60s.
2. Luồng UDP DNS (`DNSProxyServer._serve` + worker `_reply`): xử lý gói DNS và đẩy sự kiện vào `LocalStore`.
3. Luồng WebSocket (`_ws_thread`): lắng nghe lệnh tức thời và gọi `sync_policy_now()`.
4. Luồng HTTP IPC (`ThreadingHTTPServer`): phục vụ `TrayApp` đọc `/status` và gửi `/request`.

Toàn bộ truy cập SQLite trong `LocalStore` được bảo vệ bởi `threading.RLock()` kết hợp `PRAGMA journal_mode=WAL`, và biến trạng thái/chính sách trên `AgentRunner` được đồng bộ qua `self._state_lock` để tránh race condition.

---

## 4. Sổ theo dõi Nợ Kỹ thuật (Technical Debt Register)

### 4.1. Các hạng mục nợ kỹ thuật ĐÃ GIẢI QUYẾT

| Hạng mục trước đây | Cách đã xử lý triệt để | Kiểm chứng tự động |
|---|---|---|
| Lộ khóa riêng `ogk_ed25519.pem`, `ogk.db` và `__pycache__` trên Git | Thêm `.gitignore`, gỡ khỏi Git index (`git rm --cached`), xoay khóa mới cục bộ. | `git status` sạch |
| `tests/conftest.py` nạp `app.main` trước khi gán `OGK_DB` làm bẩn DB thật; `test_kid_web` lỗi khi chạy sau 21:00 | Cô lập `OGK_DB` & `OGK_KEY` vào `tempfile` ngay đầu `conftest.py`; mở khung giờ nhóm `study` trong `test_kid_web`. | Chạy lặp lại `pytest` mọi khung giờ đều `27/27 PASSED` |
| `tray_ui.py` gọi IPC không có token gây lỗi `403` | Thêm `resolve_ipc_token()` tự đọc từ `agent.db`, tự làm mới khi Service đổi khóa, bổ sung nút *Xin mở ứng dụng*. | `test_tray_ipc_token_auto_resolution` |
| Đổi luật hoặc duyệt yêu cầu phải đợi Heartbeat 60s | Bổ sung `notify_policy_ws` & `push_device_ws` đẩy qua WebSocket ngay khi commit DB. | `test_websocket_push` |
| Chưa đếm thời lượng dùng app thật và dễ nhân bội với app đa tiến trình | `AppController` gộp phiên theo tên `.exe`, cắt lát 60s mỗi kỳ heartbeat và đẩy phần dư khi tắt app/dừng Agent. | `test_app_controller_duration_multiprocess_and_group_quota` |
| Tắt/bật lại Agent bị reset giờ chơi về `0`; rủi ro chỉnh lùi giờ qua nửa đêm | Lưu `daily_state` xuống SQLite; chỉ cho phép `day_rollover` khi ngày tiến lên và không có `clock_anomaly`. | `test_daily_state_persistence_and_safe_rollover` |
| Mức `"limit"` trên DNS Proxy chưa chặn khi hết giờ giải trí hoặc khóa máy | Truyền `_dns_runtime_state` vào `DNSProxyServer` để khóa nhóm `"limit"` ngay khi hết quota hoặc khóa máy. | `test_dns_limit_and_locked_enforcement` |

### 4.2. Giới hạn Kiến trúc hiện tại & Hướng mở rộng (Known Limitations)

Đây là các đánh đổi thiết kế có chủ đích trong phạm vi đồ án môn học (không phải lỗi ngầm), cần nắm rõ để giải thích khi bảo vệ:

1. **Quét tiến trình ở User-space (chu kỳ 2 giây)**:
   - *Hiện trạng*: Dùng `psutil.process_iter` mỗi 2 giây nên ứng dụng bị cấm có thể kịp mở cửa sổ ~0.5–2 giây trước khi bị `terminate()`, và thời lượng dùng app có sai số ±2 giây.
   - *Hướng nâng cấp thực tế*: Trên sản phẩm thương mại Windows, phần này được thay bằng Kernel Driver đăng ký callback `PsSetCreateProcessNotifyRoutineEx` (đòi chứng chỉ EV Code Signing của Microsoft).
2. **Trạng thái WebSocket & Rate-limit lưu trên RAM của tiến trình Server**:
   - *Hiện trạng*: Biến `live` (danh sách WebSocket đang kết nối) và `_hits` (rate-limit) nằm trong bộ nhớ RAM của tiến trình Python, nên `uvicorn` cần chạy ở chế độ **1 worker** (mặc định).
   - *Hướng nâng cấp thực tế*: Nếu triển khai nhiều worker sau Load Balancer, chuyển `live` sang Redis Pub/Sub và `_hits` sang Redis Counter.
3. **Đếm thời lượng Web ở mức DNS (`"limit"`)**:
   - *Hiện trạng*: Vì cam kết quyền riêng tư **NT2** (không cài chứng chỉ gốc MITM để giải mã HTTPS, không đọc nội dung tab trình duyệt), DNS Proxy không tự đếm số phút xem từng trang web mà dựa vào khung giờ/hạn mức của nhóm **Giải trí (`fun`)** (ví dụ thời gian mở trình duyệt giải trí hoặc app thuộc nhóm `fun`) và tổng hạn mức ngày.
4. **Lịch sử Git commit đầu tiên (`653d4aa`)**:
   - *Hiện trạng*: Khóa `ogk_ed25519.pem` cũ từng xuất hiện ở commit đầu tiên trên GitHub. File này đã được gỡ khỏi cây thư mục Git hiện tại và khóa mới đã được sinh lại trên máy; khi triển khai thực tế tuyệt đối không dùng lại khóa trong lịch sử commit cũ.
5. **Tính năng mở rộng chưa đưa vào phạm vi đồ án**:
   - Xác thực 2 lớp `TOTP (2FA)` cho tài khoản phụ huynh và kiểm tra chữ ký nhà phát hành `Authenticode` của file `.exe` trên Windows.
