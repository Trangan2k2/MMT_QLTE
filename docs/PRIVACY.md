# Chính sách Quyền riêng tư & Tối thiểu hóa Dữ liệu (PRIVACY.md)

## 1. Bảng ánh xạ Trường dữ liệu – Mục đích – Thời hạn – Người xem

| Trường dữ liệu | Bảng / Nơi lưu | Mục đích sử dụng | Thời hạn lưu | Ai được xem |
|---|---|---|---|---|
| `parents.email`, `pw_hash` | Server (`parents`) | Xác thực phụ huynh (scrypt + salt) | Đến khi xóa tài khoản | Chỉ hệ thống xác thực |
| `children.name`, `age` | Server (`children`) | Hiển thị hồ sơ & gợi ý luật theo độ tuổi | Đến khi xóa hồ sơ | Phụ huynh & chính bé |
| `devices.name`, `fp_hash` | Server (`devices`) | Định danh máy đã ghép đôi (hash SHA-256) | Đến khi thu hồi thiết bị | Phụ huynh |
| `events.ts`, `type`, `duration_sec` | Server (`events`) & Agent (`event_queue`) | Tính thời lượng dùng máy, áp hạn mức | **Tối đa 90 ngày** (tự xóa) | Phụ huynh & chính bé (NT5) |
| `events.subject` | Server (`events`) | Tên file `.exe` hoặc tên miền cấp hai (NT2) | **Tối đa 90 ngày** (tự xóa) | Phụ huynh & chính bé (NT5) |
| `requests.kind`, `subject`, `reason` | Server (`requests`) | Đối thoại xin thêm giờ / mở app / mở trang (NT3) | Đến khi xóa dữ liệu bé | Phụ huynh & chính bé |
| `audit_log.actor`, `ip`, `action`, `old`, `new` | Server (`audit_log`) | Nhật ký minh bạch mọi thay đổi luật (NT5) | Theo vòng đời hồ sơ | Phụ huynh & chính bé |

Tên trẻ và lời nhắn trong yêu cầu được mã hóa AES-256-GCM trên server.

**Ba loại sự kiện ngoài danh sách của đề** và lý do giữ lại:

| Loại | Mục đích |
|---|---|
| `screen_time` | Tổng thời gian dùng máy trong ngày của thiết bị, để phụ huynh và trẻ thấy cùng một con số |
| `clock_anomaly` | Đề yêu cầu ghi nhận khi đồng hồ bị chỉnh (F1); không kèm dữ liệu nào khác |
| `agent_stopped` | Báo agent đã tự dừng vì không hiển thị được biểu tượng (F5) |

**Cam kết không thu thập (NT2):** Không lưu URL đầy đủ, không chụp màn hình, không ghi nội dung gõ phím (keystroke), không đọc tin nhắn, email hay tài liệu cá nhân.

---

## 2. Phiên bản dành cho trẻ em (Ngôn ngữ đơn giản)

> **Chào em!** Phần mềm **Người Bạn Đồng Hành** giúp bố mẹ cùng em sắp xếp thời gian học và chơi hợp lý.
>
> - **Phần mềm ghi lại gì?** Tên ứng dụng em mở, số phút em dùng, và tên trang web ngắn gọn (ví dụ `youtube.com`).
> - **Phần mềm KHÔNG ghi lại gì?** Không chụp màn hình, không đọc tin nhắn, không xem bài làm hay mật khẩu của em.
> - **Quyền của em:** Em luôn thấy biểu tượng phần mềm, xem được đúng những gì bố mẹ xem, và có thể bấm **Xin thêm giờ** hoặc **Trang bị chặn nhầm** bất cứ lúc nào. Dữ liệu cũ tự động xóa sau 90 ngày.
