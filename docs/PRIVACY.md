# Chính sách Quyền riêng tư & Tối thiểu hóa Dữ liệu (PRIVACY.md)

## 1. Bảng ánh xạ Trường dữ liệu – Mục đích – Thời hạn – Người xem

| Trường dữ liệu | Bảng / Nơi lưu | Mục đích sử dụng | Thời hạn lưu | Ai được xem |
|---|---|---|---|---|
| `parents.email`, `pw_hash` | Server (`parents`) | Xác thực phụ huynh (scrypt + salt) | Chưa có hạn (xem ghi chú) | Chỉ hệ thống xác thực |
| `children.name`, `age` | Server (`children`) | Hiển thị hồ sơ & gợi ý luật theo độ tuổi | Chưa có hạn (xem ghi chú) | Phụ huynh & chính bé |
| `devices.name`, `fp_hash` | Server (`devices`) | Phân biệt các máy đã ghép đôi (dấu máy chỉ lưu bản băm SHA-256) | Chưa có hạn; thu hồi thì token hết tác dụng | Phụ huynh |
| `devices.last_seen` | Server (`devices`) | Cho biết máy đang trực tuyến hay ngoại tuyến | Chỉ giữ lần gần nhất | Phụ huynh |
| `events.device_id`, `child_id` | Server (`events`) | Gắn sự kiện với đúng máy và đúng hồ sơ, để báo cáo không lẫn giữa các trẻ | **Tối đa 90 ngày** (tự xóa) | Phụ huynh & chính bé |
| `events.policy_id` | Server (`events`) & Agent (`event_queue`) | Biết luật phiên bản nào đang áp dụng lúc bị chặn, để giải thích được (NT4) | **Tối đa 90 ngày** (tự xóa) | Hệ thống |
| `events.event_id` | Server (`events`) & Agent (`event_queue`) | Khóa chống trùng khi gửi lại sau mất mạng | **Tối đa 90 ngày** (tự xóa) | Hệ thống |
| `policies.body`, `sig` | Server (`policies`) & Agent (`policy_cache`) | Luật đang áp dụng và chữ ký; giữ bản cũ để xem lại thay đổi | Chưa có hạn | Phụ huynh & chính bé |
| `commands.type`, `minutes` | Server (`commands`) | Lệnh từ xa (khóa, cộng giờ, tạm nghỉ) và trạng thái đã nhận | Chưa có hạn | Phụ huynh & chính bé |
| `sessions.token_hash`, `expires` | Server (`sessions`) | Phiên đăng nhập của phụ huynh (chỉ lưu bản băm) | Hiệu lực 12 giờ, xóa khi đăng xuất | Hệ thống |
| `events.ts`, `type`, `duration_sec` | Server (`events`) & Agent (`event_queue`) | Tính thời lượng dùng máy, áp hạn mức | **Tối đa 90 ngày** (tự xóa) | Phụ huynh & chính bé (NT5) |
| `events.subject` | Server (`events`) | Tên file `.exe` hoặc tên miền cấp hai (NT2) | **Tối đa 90 ngày** (tự xóa) | Phụ huynh & chính bé (NT5) |
| `requests.kind`, `subject`, `reason` | Server (`requests`) | Đối thoại xin thêm giờ / mở app / mở trang (NT3) | Đến khi xóa dữ liệu bé | Phụ huynh & chính bé |
| `audit_log.actor`, `ip`, `action`, `old`, `new` | Server (`audit_log`) | Nhật ký minh bạch mọi thay đổi luật (NT5) | Chưa có hạn (giữ để minh bạch) | Phụ huynh & chính bé |

Tên trẻ và lời nhắn trong yêu cầu được mã hóa AES-256-GCM trên server.

**Ghi chú về thời hạn:** nút «Xóa toàn bộ dữ liệu» xóa sự kiện và yêu cầu của trẻ trên server và trong bộ đệm của agent. Hiện **chưa có** nút xóa hồ sơ trẻ hoặc tài khoản phụ huynh; người vận hành máy chủ phải xóa trong cơ sở dữ liệu.

**Khi phụ huynh bật «Tạm nghỉ»:** agent không ghi nhận ứng dụng, trang web hay thời lượng trong suốt thời gian nghỉ. Agent chỉ nhớ tạm trong RAM địa chỉ IP của các tên miền đã phân giải (tối đa 4096 IP), để ngắt kết nối cũ khi trang bị chặn; bảng này không ghi ra đĩa, không gửi lên server và mất khi agent dừng. **Nhắc nghỉ mắt** chỉ chạy trên máy của trẻ, không gửi gì lên server. **Mật khẩu nhập khi gỡ cài đặt** chỉ gửi tới máy chủ để kiểm tra, không lưu trên máy của trẻ.

**Ba loại sự kiện ngoài danh sách của đề** và lý do giữ lại:

| Loại | Mục đích |
|---|---|
| `screen_time` | Tổng thời gian dùng máy trong ngày của thiết bị, để phụ huynh và trẻ thấy cùng một con số |
| `clock_anomaly` | Đề yêu cầu ghi nhận khi đồng hồ bị chỉnh (F1); không kèm dữ liệu nào khác |
| `agent_stopped` | Báo agent đã tự dừng vì không hiển thị được biểu tượng (F5), hoặc đã được gỡ cài đặt (F4) |

**Cam kết không thu thập (NT2):** Không lưu URL đầy đủ, không chụp màn hình, không ghi nội dung gõ phím (keystroke), không đọc tin nhắn, email hay tài liệu cá nhân.

---

## 2. Phiên bản dành cho trẻ em (Ngôn ngữ đơn giản)

> **Chào em!** Phần mềm **Người Bạn Đồng Hành** giúp bố mẹ cùng em sắp xếp thời gian học và chơi hợp lý.
>
> - **Phần mềm ghi lại gì?** Tên ứng dụng em mở, số phút em dùng, và tên trang web ngắn gọn (ví dụ `youtube.com`).
> - **Phần mềm KHÔNG ghi lại gì?** Không chụp màn hình, không đọc tin nhắn, không xem bài làm hay mật khẩu của em.
> - **Quyền của em:** Em luôn thấy biểu tượng phần mềm, xem được đúng những gì bố mẹ xem, và có thể bấm **Xin thêm giờ** hoặc **Trang bị chặn nhầm** bất cứ lúc nào. Khi bố mẹ cho **tạm nghỉ**, phần mềm cũng ngừng ghi lại. Dữ liệu cũ tự động xóa sau 90 ngày.
