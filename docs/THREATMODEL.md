# Mô hình Mối đe dọa (THREATMODEL.md) — STRIDE & ASVS

## 1. Bảng phân tích STRIDE (8 mối đe dọa)

| # | Loại STRIDE | Kịch bản đe dọa | Biện pháp đối phó trong mã nguồn |
|---|---|---|---|
| 1 | **Spoofing** | Kẻ tấn công giả mạo máy chủ gửi chính sách giả cho Agent | Chính sách JSON chuẩn hóa được ký số **Ed25519** (`ogk_ed25519.pem`); Agent xác thực chữ ký trước khi lưu/áp dụng (`verify_policy_signature`). |
| 2 | **Tampering** | **Chính trẻ là người tấn công**: chỉnh lùi đồng hồ hệ thống để kéo dài giờ chơi | `ScreenTimeTracker` dùng `time.monotonic()` để đếm giờ và đối chiếu `server_time` mỗi heartbeat, phát hiện `clock_anomaly`. Ngày và khung giờ tính theo đồng hồ neo từ máy chủ; khởi động lại với ngày giả thì bộ đếm được giữ theo từng ngày, khi có mạng thì cộng lại cả thời gian đã dùng dưới ngày giả. Hạn chính sách ngoại tuyến cũng tính theo đồng hồ này. Giới hạn: ngoại tuyến, chỉnh ngày **rồi khởi động lại** agent thì ngày giả vẫn có hiệu lực cho tới lần kết nối kế tiếp, và nếu vượt 7 ngày thì chính sách về mặc định (đặt `OGK_EXPIRE_MODE=fail-closed` để giữ nguyên). Tài khoản Windows thường không đổi được ngày giờ. |
| 3 | **Tampering** | **Chính trẻ là người tấn công**: đổi tên `game.exe` thành `notepad.exe` hoặc dùng DoH để vượt lọc DNS | `AppController` đối chiếu **SHA-256** của file thực thi; `DNSProxyServer` chặn danh sách điểm cuối **DoH** (`DOH_ENDPOINTS`) bằng `NXDOMAIN`. |
| 3b | **Tampering** | **Chính trẻ là người tấn công**: đọc `ipc.token` để tắt agent hoặc báo giả «đang nghỉ» | `/shutdown` cần thêm `admin_token` chỉ có trong `agent.db` (ACL quản trị); service chỉ nhận `/tray` từ tiến trình giao diện do chính nó mở. Giới hạn: trẻ tắt giao diện liên tục 120 giây thì service tự dừng (nguyên tắc không có chế độ ẩn), phụ huynh thấy sự kiện `agent_stopped`. |
| 3c | **Tampering** | **Chính trẻ là người tấn công**: sửa luật đã lưu trong `agent.db` rồi ngắt mạng | Thư mục có ACL quản trị; agent kiểm tra lại chữ ký Ed25519 mỗi lần đọc luật đã lưu, sai thì từ chối và dùng luật mặc định. Giới hạn: người có quyền quản trị sửa được cả khóa công khai lưu cùng tệp. |
| 3d | **Tampering** | **Chính trẻ là người tấn công**: tự gỡ phần mềm | Lệnh gỡ cần quyền quản trị và mật khẩu của đúng phụ huynh; nhập sai được ghi nhật ký và dùng chung bộ đếm khóa 5 lần với trang đăng nhập. Giới hạn: người có quyền quản trị Windows vẫn xóa được service bằng `sc.exe` (đề cấm chống gỡ kiểu mã độc). |
| 4 | **Repudiation** | Phụ huynh hoặc trẻ phủ nhận việc thay đổi luật hoặc gửi yêu cầu | Mọi thay đổi chính sách, lệnh từ xa, ghép đôi và xóa dữ liệu đều ghi vào `audit_log` (ai, lúc nào, IP, giá trị cũ/mới) và hiển thị công khai (NT5). |
| 5 | **Information Disclosure** | Lộ dữ liệu riêng tư (URL đầy đủ, truy cập chéo hồ sơ gia đình khác - IDOR) | Regex `subject` ở `EventIn` từ chối URL đầy đủ (`422`); `own_child()` luôn lọc `Child.parent_id == p.id` ở tầng truy vấn SQL. |
| 6 | **Denial of Service** | Brute-force đăng nhập, spam ghép đôi hoặc gửi hàng loạt yêu cầu/sự kiện | Rate-limit theo IP/thiết bị (`rate()`), khóa tài khoản 15 phút sau 5 lần đăng nhập sai, giới hạn lô tối đa 200 sự kiện. |
| 7 | **Elevation of Privilege** | Chiếm quyền phiên đăng nhập phụ huynh hoặc CSRF từ trang độc hại | Mật khẩu băm `scrypt`, cookie `HttpOnly` + `SameSite=Lax` (+ `Secure` khi HTTPS), kiểm tra CSRF token cho mọi POST. |
| 8 | **Abuse / Stalkerware** | **Sản phẩm bị lạm dụng để theo dõi người lớn (stalkerware)** | Không có chế độ ẩn: biểu tượng khay bắt buộc hiển thị, service mở lại nếu bị tắt và tự dừng sau 120 giây nếu không hiện được (NT1), ghép đôi cần mã 8 ký tự + tick đồng ý, dữ liệu tối thiểu (NT2), tự xóa sau 90 ngày, có nút xóa sạch dữ liệu. |
| 9 | **Spoofing / DoS** | Server mở ra Internet (`host_public.sh`): người lạ tự đăng ký, giả `X-Forwarded-For` để né rate-limit | `OGK_REGISTER=closed`, chỉ nghe `127.0.0.1` sau tunnel HTTPS, `ip()` lấy IP ngoài cùng bên phải do proxy ghi. Rủi ro còn lại: biết email có thể cố tình nhập sai để khóa tài khoản 15 phút; chưa có 2FA. |

## 2. Checklist OWASP ASVS (Mức cơ bản)
- [x] **V2 Xác thực**: `scrypt` (N=16384, r=8, p=1), mật khẩu ≥ 10 ký tự, khóa tạm sau 5 lần sai, rate-limit.
- [x] **V3 Quản lý phiên**: Token ngẫu nhiên 256-bit (`secrets.token_urlsafe(32)`), lưu SHA-256 hash trong DB, cookie `HttpOnly` + `SameSite=Lax`, hủy phiên khi logout.
- [x] **V4 Kiểm soát truy cập**: `own_child()` chống IDOR ở tầng truy vấn, phân tách `parent_of` và `dev_auth` / `kid_of`, token thiết bị (kể cả trang `/kid`) hết hạn 15 phút + refresh token.
- [x] **V5 Kiểm tra đầu vào**: Pydantic validation (`EventIn`, `ReqIn`), regex chống URL đầy đủ, parameterized queries của SQLAlchemy.
- [x] **V6 Mã hóa**: Ed25519 cho toàn vẹn chính sách, SHA-256 cho token/mã ghép đôi/hash file `.exe`. AES-256-GCM cho tên trẻ, lời nhắn, giá trị cũ/mới trong nhật ký (server) và token (agent, khóa bọc DPAPI).
- [x] **V9 Kênh truyền**: TLS 1.2+, agent ghim CA (`server_ca.pem`) và từ chối kết nối khi không khớp. Chế độ `http://` chỉ dùng để chạy thử trên một máy.
- [x] **V4 Vai trò**: `parent`, `admin` (chỉ số liệu vận hành) và quyền xem của trẻ qua token thiết bị.
- [ ] **V2 Hai yếu tố (TOTP)**: chưa làm.
