t # Kịch bản quay video demo, bản 5–7 phút

Đề yêu cầu video 5–7 phút, có phụ đề hoặc thuyết minh tiếng Việt, nộp tại `demo/video.mp4`. Bản này dài khoảng 6 phút 30 giây.

Hai người nói, mỗi người đóng một vai:

- **An** là phụ huynh, thao tác trên dashboard.
- **Duy** là bé Bình, thao tác trên máy Windows của bé.

| Cảnh | Thời điểm | Nội dung |
| --- | --- | --- |
| 1 | 0:00–0:40 | Giới thiệu nhóm và kiến trúc |
| 2 | 0:40–1:20 | Ghép đôi có sự đồng ý của trẻ |
| 3 | 1:20–2:15 | Hết giờ, xin thêm giờ, duyệt trên điện thoại |
| 4 | 2:15–3:20 | Lọc web bằng DNS, SafeSearch, Wireshark |
| 5 | 3:20–3:55 | Chặn ứng dụng, kể cả khi đổi tên |
| 6 | 3:55–4:35 | Khóa từ xa, tạm nghỉ của phụ huynh |
| 7 | 4:35–5:35 | Mất mạng và chống vượt rào |
| 8 | 5:35–6:00 | Báo cáo và quyền riêng tư |
| 9 | 6:00–6:30 | Số liệu, giới hạn, kết |

## Chuẩn bị

Dữ liệu mẫu, `C:\OGKTest\game.exe`, lệnh ngắt mạng và cách xử lý sự cố xem ở `Kịch bản quay video demo.md`. Bản này có thêm các việc sau.

**Chạy bằng HTTPS** (thay cho cổng 8000 trong bản dài). Trên máy phụ huynh, đã bật `.venv`:

```bash
python scripts/make_lab_cert.py IP_MÁY_PHỤ_HUYNH localhost
OGK_SECURE=1 uvicorn app.main:app --host 0.0.0.0 --port 8443 --ssl-certfile certs/server.pem --ssl-keyfile certs/server_key.pem
```

- Mở cổng 8443 trên tường lửa máy phụ huynh.
- Chép `certs/ca.pem` vào thư mục dự án trên máy của bé. Không chép `server_key.pem`.
- Thêm `ca.pem` vào mục chứng chỉ tin cậy của trình duyệt phụ huynh và của điện thoại, để không hiện cảnh báo chứng chỉ khi quay.

**Điện thoại:** cùng mạng với máy phụ huynh, đăng nhập sẵn dashboard, bật quay màn hình và tắt thông báo.

**Đo độ trễ (không bắt buộc đo lại):** trên máy của bé, khi agent đang chạy, mở PowerShell quyền Administrator:

```powershell
python scripts\bench.py policy --server https://IP_MÁY_PHỤ_HUYNH:8443 --ca-file ca.pem --email EMAIL --child MÃ_SỐ_BÉ
```

Đã đo ngày 28/12: p50 = 32,5 ms, p95 = 62,6 ms, số liệu thô ở `docs/BaoCao/so_lieu/policy_https.csv`. Nếu đo lại, thay tệp này rồi sửa số trong báo cáo và trang số liệu ở cảnh 9.

**Thứ tự quay:** cảnh 2 trước, rồi cài service như bản dài, sau đó các cảnh còn lại. Quay cảnh 7 sau cùng vì có chỉnh đồng hồ.

---

## Cảnh 1. Giới thiệu nhóm và kiến trúc (0:00–0:40)

**Hình:** Duy và An cùng lộ mặt, 8 giây. Trang bìa có tên và MSSV cả nhóm. Sau đó là sơ đồ kiến trúc ở mục 3.1 của `BaoCao.docx`; nói tới phần nào thì khoanh phần đó.

> **An:** Chào thầy cô, em là Trang Trường An.
>
> **Duy:** Em là Trần Hồ Hoàng Duy. Nhóm em xin trình bày «Người Bạn Đồng Hành», ứng dụng giúp phụ huynh quản lý việc dùng máy tính mà không theo dõi lén con.
>
> **An:** Hệ thống có ba phần. Phụ huynh đặt luật trên dashboard web. Server FastAPI giữ luật và ký số từng phiên bản. Agent trên máy Windows của bé kiểm tra chữ ký rồi mới áp dụng.
>
> **Duy:** Agent luôn là bên chủ động kết nối, qua HTTPS và WebSocket. Trong video, An là phụ huynh, còn em là bé Bình.

## Cảnh 2. Ghép đôi (0:40–1:20)

**Làm:**

1. An: «Hồ sơ & Độ tuổi» → «Tạo mã ghép đôi».
2. Duy, trong Git Bash: `./agent_setup.sh --new --server https://IP_MÁY_PHỤ_HUYNH:8443 --ca-file ca.pem`. Cắt đoạn chờ.
3. Duy nhập mã, **chưa** đánh dấu đồng ý, bấm «Ghép đôi & Bắt đầu» để thấy bị từ chối. Đánh dấu rồi bấm lại.
4. Dashboard báo đã kết nối. Duy chỉ vào biểu tượng khay.

**Chữ trên hình:** «Mã dùng một lần, hạn 10 phút», «Chưa đồng ý: bị từ chối», «Biểu tượng luôn hiện».

> **An:** Đầu tiên là ghép máy. Em tạo một mã tám ký tự. Mã chỉ dùng một lần và hết hạn sau 10 phút.
>
> **Duy:** Trên máy của bé, em nhập mã. Cửa sổ này nói rõ phần mềm sẽ ghi gì và không ghi gì. Em thử bấm luôn khi chưa đồng ý, và bị từ chối. Đọc xong, em đánh dấu đồng ý thì mới ghép được.
>
> **An:** Dashboard báo máy của bé đã kết nối.
>
> **Duy:** Từ giờ biểu tượng luôn hiện dưới khay. Phần mềm không có chế độ chạy ẩn.

## Cảnh 3. Hết giờ và xin thêm giờ (1:20–2:15)

**Làm:**

1. An: «Ứng dụng & Khung giờ», lướt lịch tuần 7×48. Đặt giới hạn bằng số phút đã dùng cộng 1, bấm «Lưu giới hạn».
2. Duy: cửa sổ nhắc giờ hiện ra, rồi máy khóa. **Tua nhanh và ghi hệ số tua.**
3. Duy, trên màn hình khóa: xin thêm 30 phút, lý do «Con làm nốt bài tập Toán».
4. An: mở dashboard **trên điện thoại** → «Yêu cầu» → «Duyệt». Máy của bé tự mở.

**Chữ trên hình:** «Còn 60 giây để lưu bài», «Lý do khóa», «Duyệt trên điện thoại».

> **An:** Phụ huynh đặt số phút mỗi ngày và lịch tuần, chia theo từng nửa giờ. Để thử, em đặt giới hạn chỉ hơn số phút đã dùng một phút.
>
> **Duy:** Máy không khóa đột ngột. Bé được nhắc trước ở mốc 10, 5 và 1 phút, rồi có thêm 60 giây để lưu bài. Đoạn này nhóm em tua nhanh.
>
> **Duy:** Hết giờ, màn hình khóa nói rõ lý do. Em đang làm dở bài tập nên xin thêm 30 phút.
>
> **An:** Em nhận được yêu cầu ngay trên điện thoại. Không cần cài ứng dụng, chỉ cần mở trình duyệt. Em đọc lý do rồi bấm duyệt.
>
> **Duy:** Máy của bé tự mở lại.

## Cảnh 4. Lọc web bằng DNS (2:15–3:20)

**Làm:**

1. Duy mở `khanacademy.org`, rồi `facebook.com`. Để cửa sổ giải thích trên hình 3 giây.
2. Hình vẽ 8 giây: Trình duyệt → Agent 127.0.0.1 → (bị chặn) «No such name» / (được phép) DNS bên ngoài.
3. Duy chạy `nslookup facebook.com 127.0.0.1` và `nslookup www.google.com 127.0.0.1`.
4. Wireshark: mở `docs/BaoCao/so_lieu/dns_facebook.pcap`, lọc `udp.port == 53`, phóng to dòng hỏi và dòng trả lời.

**Chữ trên hình:** «Bị chặn: Non-existent domain», «Google → SafeSearch», «Gói hỏi», «Gói trả lời: No such name».

> **Duy:** Khan Academy là trang học tập nên vào bình thường. Còn Facebook thuộc nhóm mạng xã hội, không mở được. Bé thấy ngay lý do, và có thể báo nếu bị chặn nhầm.
>
> **An:** Phần này gắn trực tiếp với môn học. Trước khi mở trang, trình duyệt phải hỏi DNS để lấy địa chỉ IP. Câu hỏi đó tới agent ở địa chỉ 127.0.0.1. Tên miền được phép thì agent hỏi tiếp DNS bên ngoài. Tên miền bị cấm thì agent trả lời là không tồn tại.
>
> **Duy:** Em kiểm tra bằng nslookup. Facebook không có địa chỉ. Còn Google được chuyển sang SafeSearch, tức là chế độ tìm kiếm an toàn.
>
> **An:** Đây là gói tin nhóm em bắt bằng Wireshark: một gói hỏi Facebook, và một gói trả lời «No such name». Agent chỉ thấy tên miền, không giải mã HTTPS, nên không đọc được nội dung bé xem.

## Cảnh 5. Chặn ứng dụng (3:20–3:55)

**Làm:** An đã thêm sẵn `notepad.exe`, đổi sang «Đang chặn». Duy mở Notepad, rồi mở `C:\OGKTest\game.exe`, cách nhau hơn 30 giây và cắt đoạn chờ.

**Chữ trên hình:** «game.exe = Notepad đổi tên», «Cùng mã SHA-256».

> **An:** Với ứng dụng, em chặn thử Notepad.
>
> **Duy:** Em mở Notepad. Chương trình bị đóng, kèm cửa sổ nói lý do và ai đặt luật.
>
> **Duy:** Bây giờ em thử lách. Đây vẫn là Notepad, nhưng em đã đổi tên thành game chấm exe. Kết quả là vẫn bị đóng.
>
> **An:** Đổi tên không làm thay đổi nội dung tệp, nên mã băm SHA-256 vẫn như cũ. Agent so mã băm chứ không chỉ so tên.

## Cảnh 6. Điều khiển từ xa (3:55–4:35)

**Làm:**

1. An: «Điều khiển từ xa» → «Khóa máy ngay». Quay cả hai màn hình **không cắt**. Sau đó bấm «Mở khóa».
2. An bấm «Tạm nghỉ 2 giờ». Duy chạy `nslookup facebook.com 127.0.0.1`, lần này có địa chỉ.
3. An bấm «Kết thúc tạm nghỉ».

**Chữ trên hình:** đồng hồ chạy từ lúc bấm tới lúc máy khóa, đo trên chính đoạn quay; «Tạm nghỉ: còn 2 giờ».

> **An:** Khi cần, phụ huynh khóa máy từ xa. Em bấm khóa.
>
> **Duy:** Máy của bé khóa gần như ngay lập tức. Agent giữ sẵn kết nối WebSocket, nên không phải đợi tới lượt hỏi server tiếp theo.
>
> **An:** Em mở khóa lại. Khi cả nhà muốn nghỉ, em bấm tạm nghỉ hai giờ.
>
> **Duy:** Lúc này Facebook đã có địa chỉ trở lại. Trong thời gian tạm nghỉ, phần mềm cũng ngừng ghi nhận.
>
> **An:** Em kết thúc tạm nghỉ sớm. Mọi lệnh đều nằm trong nhật ký mà bé xem được.

## Cảnh 7. Mất mạng và chống vượt rào (4:35–5:35)

**Làm:** quay theo đúng thứ tự này, vì cần có mạng để đồng bộ lại giờ.

1. Ngắt mạng máy của bé. Duy chạy `nslookup facebook.com 127.0.0.1`, vẫn bị chặn. Nối lại mạng, «Hàng đợi sự kiện» về 0.
2. Duy, PowerShell thường: `sc.exe stop OGKService`, bị từ chối.
3. Duy, PowerShell quyền Administrator: `Set-Date (Get-Date).AddHours(-3)`. Số phút đã dùng không giảm. Dashboard hiện cảnh báo, tua nhanh đoạn chờ.
4. Quay xong, bật lại «Set time automatically».

**Chữ trên hình:** «Đã ngắt mạng», «Access is denied», «Lùi 3 giờ: số phút không đổi», «Cảnh báo cho phụ huynh».

> **Duy:** Nếu mất mạng thì sao? Em ngắt mạng máy của bé rồi hỏi lại Facebook. Trang vẫn bị chặn, vì luật đã lưu sẵn trên máy.
>
> **An:** Có mạng lại, agent tự kết nối và gửi bù những gì đã ghi. Hàng đợi trở về 0.
>
> **Duy:** Tiếp theo em thử vượt rào. Em dùng tài khoản thường để dừng dịch vụ, và Windows từ chối.
>
> **Duy:** Giả sử bé có cả quyền quản trị, em lùi đồng hồ ba tiếng. Số phút đã dùng không giảm, vì agent đếm bằng đồng hồ đơn điệu, không phụ thuộc giờ Windows.
>
> **An:** Phía phụ huynh nhận được cảnh báo chỉnh giờ. Phần mềm không cố giấu mình hay chống gỡ như mã độc. Nhóm em chọn báo cho phụ huynh biết, để hai bên nói chuyện với nhau.

## Cảnh 8. Báo cáo và quyền riêng tư (5:35–6:00)

**Làm:** An mở «Báo cáo». Duy mở tab «Hôm nay em đã dùng gì», rồi «Nhật ký luật». An chỉ vào nút «Xóa toàn bộ dữ liệu», **không bấm**.

**Chữ trên hình:** «Có ghi: tên ứng dụng, tên miền, thời lượng», «Tự xóa sau 90 ngày».

> **An:** Báo cáo cho biết bé dùng ứng dụng nào, bao lâu, và trang nào bị chặn.
>
> **Duy:** Bé cũng xem được số liệu của mình và nhật ký đổi luật. Phần mềm không chụp màn hình, không đọc tin nhắn.
>
> **An:** Dữ liệu tự xóa sau 90 ngày, hoặc phụ huynh xóa bất cứ lúc nào.

## Cảnh 9. Số liệu, giới hạn, kết (6:00–6:30)

**Hình:** trang số liệu 13 giây, trang giới hạn 12 giây, trang kết 5 giây.

| Trang số liệu | |
| --- | --- |
| 23/23 | miền cần chặn đều bị chặn |
| 0/20 | trang giáo dục bị chặn nhầm |
| ≈ 0,06 giây | luật mới có hiệu lực (p95, 30 lần đo qua HTTPS, máy ảo Windows 11) |
| 211 | kiểm thử tự động đạt trên Linux; Windows: 205 đạt, 6 bỏ qua |

**Trang giới hạn:** «Truy cập bằng địa chỉ IP», «VPN (mới phân tích, chưa thử)», «Hỏi thẳng DNS ngoài như 8.8.8.8», «Mới thử trên một máy ảo».

**Trang kết:** tên cả nhóm và địa chỉ mã nguồn.

> **Duy:** Khi đo, 23 trên 23 miền cần chặn đều bị chặn, không chặn nhầm trang giáo dục nào. Luật mới có hiệu lực sau chưa tới 0,1 giây.
>
> **An:** Vẫn còn giới hạn: truy cập bằng địa chỉ IP, dùng VPN, hoặc tự hỏi thẳng DNS bên ngoài thì có thể vượt qua. Hướng tiếp theo là lọc sâu hơn bằng Windows Filtering Platform.
>
> **Duy và An:** Cảm ơn thầy cô đã theo dõi.

---

## Khi dựng

- Góc trên hiện tên cảnh; dùng một kiểu khung khoanh và nhãn cho cả video.
- Đoạn nào tua nhanh thì ghi rõ hệ số, ví dụ «Tua nhanh ×8».
- Thu tiếng riêng rồi ghép, để lời không bị ngắt khi thao tác.
- Phụ đề lấy từ lời thoại trong tệp này, không dùng nguyên phụ đề tự động.
- Phóng to vùng đang nói tới; chữ terminal phải đọc được trên điện thoại.

**Nếu quá 7 phút**, cắt theo thứ tự: bước 2 của cảnh 7, bước 2 và 3 của cảnh 6, lịch tuần ở cảnh 3.

## Trước khi nộp

- Tổng thời lượng nằm trong 5–7 phút, có phụ đề hoặc thuyết minh.
- Số trên trang số liệu khớp với `BaoCaoKyThuatMang.pdf`.
- Không lộ email thật, mật khẩu, thông báo riêng, thanh dấu trang.
- Lưu thành `demo/video.mp4`; nếu đăng YouTube thì dán link vào trang bìa báo cáo.
