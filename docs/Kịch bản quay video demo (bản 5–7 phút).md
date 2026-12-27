# Kịch bản quay video demo, bản 5–7 phút

Đề yêu cầu video 5–7 phút, có phụ đề hoặc thuyết minh tiếng Việt, nộp tại `demo/video.mp4`. Bản này dài khoảng 6 phút 30 giây. Phần chuẩn bị máy, dữ liệu mẫu và cách xử lý sự cố xem ở `Kịch bản quay video demo.md`.

| Cảnh | Thời điểm | Nội dung |
| --- | --- | --- |
| 1 | 0:00–0:35 | Mở đầu và kiến trúc |
| 2 | 0:35–1:15 | Ghép đôi có sự đồng ý của trẻ |
| 3 | 1:15–2:15 | Hết giờ, xin thêm giờ |
| 4 | 2:15–3:00 | Chặn ứng dụng, kể cả khi đổi tên |
| 5 | 3:00–4:05 | Lọc web bằng DNS, SafeSearch, Wireshark |
| 6 | 4:05–4:50 | Khóa từ xa, tạm nghỉ của phụ huynh |
| 7 | 4:50–5:50 | Chống vượt rào, chạy khi mất mạng |
| 8 | 5:50–6:30 | Quyền riêng tư, giới hạn, kết |

## Cảnh 1. Mở đầu và kiến trúc (0:00–0:35)

**Làm:** Trang bìa 10 giây, rồi sơ đồ kiến trúc ở mục 3.1 của `BaoCao.docx`.

> Chào thầy cô. Nhóm em làm «Người Bạn Đồng Hành»: phụ huynh đặt luật dùng máy tính, còn trẻ biết rõ luật, biết phần mềm ghi gì và được lên tiếng.
>
> Phụ huynh dùng dashboard web. Server FastAPI giữ luật và ký số từng phiên bản. Agent trên máy Windows của trẻ kiểm tra chữ ký rồi áp dụng, kể cả khi mất mạng.

## Cảnh 2. Ghép đôi (0:35–1:15)

**Làm:** Tạo mã 8 ký tự. Trên máy của bé, nhập mã khi **chưa** đánh dấu đồng ý để thấy bị từ chối, rồi đánh dấu và ghép. Chỉ vào biểu tượng khay.

> Mã ghép chỉ dùng một lần, hạn 10 phút. Bé đọc phần mềm sẽ ghi gì; chưa đồng ý thì không ghép được. Biểu tượng luôn hiện dưới khay, không có chế độ chạy ẩn.

## Cảnh 3. Hết giờ và xin thêm giờ (1:15–2:15)

**Làm:** Lướt lịch tuần 7×48. Đặt giới hạn bằng số phút đã dùng cộng 1. Tua nhanh tới lúc khóa, **ghi chữ «tua nhanh»**. Trên màn hình khóa, xin thêm 30 phút; phụ huynh duyệt; máy tự mở.

> Máy nhắc trước ở mốc 10, 5, 1 phút và cho 60 giây để lưu bài. Hết giờ, màn hình khóa nêu lý do. Bé gửi lời nhắn xin thêm giờ, phụ huynh duyệt là máy mở.

## Cảnh 4. Chặn ứng dụng (2:15–3:00)

**Làm:** Chặn `notepad.exe` trên dashboard. Mở Notepad, rồi mở `C:\OGKTest\game.exe` (bản Notepad đổi tên), cách nhau hơn 30 giây và cắt đoạn chờ.

> Notepad bị đóng, kèm cửa sổ nói lý do và ai đặt luật. Đổi tên thành game chấm exe vẫn bị nhận ra, vì agent so mã băm SHA-256.

## Cảnh 5. Lọc web bằng DNS (3:00–4:05)

**Làm:** Mở `khanacademy.org`, rồi `facebook.com`. Chạy `nslookup facebook.com 127.0.0.1` và `nslookup www.google.com 127.0.0.1`. Mở tệp `docs/BaoCao/so_lieu/dns_facebook.pcap` bằng Wireshark.

> Trình duyệt phải hỏi DNS trước khi mở trang, và câu hỏi đó tới agent ở 127.0.0.1. Tên miền bị cấm thì agent trả lời là không tồn tại: đây là gói hỏi, đây là gói «No such name». Với Google, agent trả về địa chỉ SafeSearch. Cách này không giải mã HTTPS nên không đọc nội dung bé xem.

## Cảnh 6. Điều khiển từ xa (4:05–4:50)

**Làm:** Bấm «Khóa máy ngay», quay cả hai màn hình **không cắt**. Bấm «Mở khóa». Bấm «Tạm nghỉ 2 giờ», mở được `facebook.com`, rồi «Kết thúc tạm nghỉ».

> Lệnh khóa tới máy gần như ngay lập tức qua WebSocket. Khi cả nhà muốn nghỉ, phụ huynh tạm dừng mọi kiểm soát trong 2 giờ; lúc đó phần mềm cũng ngừng ghi nhận. Mọi lệnh đều có trong nhật ký mà bé xem được.

## Cảnh 7. Chống vượt rào và mất mạng (4:50–5:50)

**Làm:** PowerShell thường: `sc.exe stop OGKService` bị từ chối. PowerShell quyền Administrator: lùi giờ 3 tiếng, số phút đã dùng không giảm, dashboard hiện cảnh báo. Ngắt mạng máy của bé, `nslookup facebook.com 127.0.0.1` vẫn bị chặn; nối lại, hàng đợi sự kiện về 0. Xong bật lại giờ tự động.

> Tài khoản thường không dừng được dịch vụ. Lùi đồng hồ không thêm được giờ, vì agent đếm bằng đồng hồ đơn điệu, và phụ huynh nhận cảnh báo. Mất mạng thì luật đã lưu vẫn chạy, có mạng lại thì agent gửi bù.

## Cảnh 8. Quyền riêng tư, giới hạn, kết (5:50–6:30)

**Làm:** Tab «Hôm nay em đã dùng gì» trên máy của bé, báo cáo trên dashboard, nút «Xóa toàn bộ dữ liệu» (không bấm). Trang cuối: tên nhóm và địa chỉ mã nguồn.

> Phần mềm chỉ lưu tên ứng dụng, tên miền và thời lượng, tự xóa sau 90 ngày. Bé xem được cùng số liệu với bố mẹ. Giới hạn: lọc bằng DNS không chặn được truy cập thẳng bằng địa chỉ IP, và VPN có thể vượt qua. Cảm ơn thầy cô đã theo dõi.

## Trước khi nộp

- Tổng thời lượng nằm trong 5–7 phút, có phụ đề hoặc thuyết minh.
- Không lộ email thật, mật khẩu, thông báo riêng.
- Lưu thành `demo/video.mp4`; nếu đăng YouTube thì dán link vào trang bìa báo cáo.
