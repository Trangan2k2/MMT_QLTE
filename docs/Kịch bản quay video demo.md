# Kịch bản quay video demo «Người Bạn Đồng Hành»

Thời lượng dự kiến khoảng 10 phút 40 giây, gồm 11 cảnh. Mỗi cảnh quay riêng rồi ghép lại. Người nói là gợi ý chia đều, nhóm đổi tùy ý.

| Cảnh | Thời điểm | Nội dung | Người nói |
| --- | --- | --- | --- |
| 1 | 0:00–0:35 | Mở đầu | Dũng |
| 2 | 0:35–1:30 | Kiến trúc mạng | Dũng |
| 3 | 1:30–2:40 | Ghép đôi có sự đồng ý của trẻ | Dũng |
| 4 | 2:40–4:00 | Giới hạn thời gian, xin thêm giờ | Dũng |
| 5 | 4:00–5:15 | Chặn ứng dụng, kể cả khi đổi tên | An |
| 6 | 5:15–6:40 | Lọc web bằng DNS, SafeSearch, Wireshark | An |
| 7 | 6:40–7:25 | Khóa máy từ xa | An |
| 8 | 7:25–8:15 | Báo cáo và quyền riêng tư | Duy |
| 9 | 8:15–9:30 | Chống vượt rào, chạy khi mất mạng | Duy |
| 10 | 9:30–10:30 | Kết quả đo, ưu điểm, giới hạn | Duy |
| 11 | 10:30–10:40 | Kết | Cả nhóm |

Trong mỗi cảnh, phần **Làm** là thao tác trên màn hình, phần **Nói** là lời thoại. «Máy phụ huynh» là máy chạy server và mở dashboard. «Máy của bé» là máy ảo Windows 11.

## Chuẩn bị trước khi quay

**Chung**

- Quay trong khoảng 06:00–21:00. Ngoài giờ này luật mặc định sẽ khóa máy của bé.
- Tắt thông báo, đóng tab riêng tư, phóng to trình duyệt 125% và tăng cỡ chữ terminal.
- Đặt cửa sổ máy của bé bên trái, dashboard bên phải, để một khung hình thấy cả hai.
- Chỉ dùng các trang ghi trong kịch bản. Đề trừ điểm nếu truy cập trang người lớn.

**Máy phụ huynh** (hai terminal, đã bật `.venv`)

1. Server chính, dùng cho mọi cảnh:
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
2. Server dữ liệu mẫu, chỉ dùng cho cảnh 8. Dữ liệu nằm ở tệp riêng nên không lẫn với dữ liệu thật:
   ```bash
   export OGK_DB=sqlite:///mau_quay.db
   python scripts/seed_demo.py
   uvicorn app.main:app --port 8001
   ```
   Mở `http://localhost:8001` trong **cửa sổ ẩn danh** (dùng cửa sổ thường sẽ làm văng đăng nhập ở cổng 8000). Tài khoản `phuhuynh@demo.vn`, mật khẩu `matkhau-demo-123`.
3. Chép sẵn `notepad.exe` từ máy của bé sang máy phụ huynh.

**Máy của bé**

1. Chỉnh lại đồng hồ cho đúng và bật «Set time automatically».
2. Bật tường lửa Windows. Khi tường lửa tắt, quy tắc chặn DNS mã hóa không có tác dụng.
3. Tạo bản Notepad đổi tên cho cảnh 5, rồi mở thử cả hai tệp:
   ```powershell
   mkdir C:\OGKTest
   copy C:\Windows\System32\notepad.exe C:\OGKTest\game.exe
   ```
4. Mở sẵn tệp `docs\BaoCao\so_lieu\dns_facebook.pcap` bằng Wireshark.

**Thứ tự quay:** quay cảnh 3 trước, khi agent chưa cài thành service. Quay xong, đóng agent, mở PowerShell bằng quyền Administrator trong thư mục dự án, bật `.venv` rồi chạy:

```powershell
.\scripts\ogk_service.ps1 -Action install
.\scripts\ogk_service.ps1 -Action start
```

Chờ biểu tượng khay hiện lại (khoảng 30 giây) rồi quay các cảnh từ 4 đến 9.

---

## Cảnh 1. Mở đầu (0:00–0:35)

**Làm:** Hiện trang bìa: tên đồ án, môn Mạng máy tính, trường, tên ba thành viên. 10 giây cuối chuyển sang hình dashboard đặt cạnh giao diện của bé.

**Nói:**

> Chào thầy cô và các bạn. Nhóm em gồm Nguyễn Trí Dũng, Trang Trường An và Trần Hồ Hoàng Duy.
>
> Phụ huynh muốn con dùng máy tính vừa đủ và an toàn, nhưng theo dõi lén thì làm mất lòng tin của con. Vì vậy nhóm em làm «Người Bạn Đồng Hành»: phụ huynh đặt luật, còn trẻ biết rõ luật, biết phần mềm ghi gì và có quyền lên tiếng.

## Cảnh 2. Kiến trúc mạng (0:35–1:30)

**Làm:** Hiện sơ đồ kiến trúc ở mục 3.1 của báo cáo. Chỉ lần lượt vào dashboard, server, agent, rồi đường WebSocket và DNS.

**Nói:**

> Hệ thống có ba phần. Phụ huynh dùng dashboard trên trình duyệt. Server viết bằng FastAPI giữ luật và dữ liệu. Trên máy Windows của trẻ có một agent chạy nền.
>
> Agent chủ động nối tới server, nên máy của trẻ không cần mở cổng ra ngoài. Kết nối WebSocket giúp luật mới và lệnh khóa tới máy gần như ngay lập tức. Mất kết nối thì agent dùng luật đã lưu, rồi đồng bộ khi có mạng lại.
>
> Mỗi bộ luật được server ký số bằng Ed25519. Agent kiểm tra chữ ký trước khi áp dụng, nên luật bị sửa trên đường truyền sẽ bị từ chối.
>
> Để lọc web, agent làm máy chủ DNS ngay trên máy của trẻ, ở cổng 53.

## Cảnh 3. Ghép đôi có sự đồng ý của trẻ (1:30–2:40)

**Làm:**

1. Dashboard cổng 8000: «Tạo tài khoản phụ huynh» bằng email không có thật, ví dụ `demo@ogk.vn`. Thêm bé tên «Bình», **tuổi 10**.
2. «Hồ sơ & Độ tuổi» → «Tạo mã ghép đôi».
3. Máy của bé, trong Git Bash: `./agent_setup.sh --new --server http://IP_MÁY_PHỤ_HUYNH:8000`. Cắt đoạn chờ.
4. Nhập mã nhưng **chưa** đánh dấu đồng ý, bấm «Ghép đôi & Bắt đầu» để thấy bị từ chối. Đánh dấu rồi bấm lại.
5. Quay cảnh dashboard tự hiện «Kết nối thành công!», rồi biểu tượng khay và cửa sổ «Máy của em».

**Nói:**

> Em tạo tài khoản phụ huynh và thêm bé Bình, 10 tuổi. Bộ luật ban đầu được tạo theo tuổi của bé.
>
> Để ghép máy, em tạo một mã 8 ký tự. Mã chỉ dùng một lần và hết hạn sau 10 phút.
>
> Trên máy của bé chỉ cần chạy một lệnh. Trước khi ghép, bé được đọc phần mềm sẽ ghi gì. Nếu bé chưa đồng ý, phần mềm không cho ghép.
>
> Bé đồng ý, và dashboard báo ngay là đã kết nối.
>
> Phần mềm luôn có biểu tượng dưới khay. Mở ra, bé thấy số phút đã dùng, luật đang áp dụng và những gì được ghi lại. Không có chế độ chạy ẩn.

## Cảnh 4. Giới hạn thời gian và xin thêm giờ (2:40–4:00)

**Làm:**

1. «Ứng dụng & Khung giờ»: lướt qua lịch tuần 7×48 ô.
2. Xem số phút đã dùng ở «Máy của em», gọi là X. Đặt cả hai ô «Ngày thường» và «Cuối tuần» bằng **X + 1**, bấm «Lưu giới hạn».
3. Máy của bé hiện cửa sổ nhắc giờ. Khoảng 2 phút sau máy khóa. **Tua nhanh đoạn chờ** và ghi chữ «tua nhanh» lên hình.
4. Trên màn hình khóa: «Xin thêm giờ», nhập **30 phút**, lý do «Con làm nốt bài tập Toán».
5. Dashboard hiện thông báo → «Yêu cầu» → «Duyệt». Máy của bé tự mở.

**Nói:**

> Phụ huynh đặt được số phút mỗi ngày, riêng cho ngày thường và cuối tuần, cùng lịch tuần chia theo từng nửa giờ.
>
> Em đặt giới hạn sát với số phút bé đã dùng để thử. Máy không khóa đột ngột: phần mềm nhắc trước ở mốc 10 phút, 5 phút, 1 phút, rồi cho thêm 60 giây để lưu bài.
>
> Bây giờ đã hết giờ. Màn hình khóa nói rõ lý do, và bé gửi được lời nhắn ngay tại đây. Em xin thêm 30 phút để làm nốt bài tập.
>
> Phụ huynh nhận yêu cầu kèm lý do và bấm duyệt. Máy của bé tự mở khóa. Đây là điều nhóm em muốn: luật rõ ràng, nhưng hai bên vẫn nói chuyện được với nhau.

## Cảnh 5. Chặn ứng dụng (4:00–5:15)

**Làm:**

1. «Ứng dụng & Khung giờ» → «Chọn file .exe», chọn `notepad.exe`, nhóm Học tập, «Thêm ứng dụng». Bấm «Đang cho phép» để đổi thành «Đang chặn».
2. Máy của bé: mở Notepad. Notepad bị đóng, cửa sổ «Giải thích lý do chặn» hiện ra.
3. **Chờ hơn 30 giây** (cắt khi dựng), rồi mở `C:\OGKTest\game.exe`. Mở sớm hơn thì tệp vẫn bị đóng nhưng cửa sổ giải thích không hiện lại.
4. Bấm «Xin mở ngay» (cửa sổ tự tắt sau 10 giây), nhập lý do. Dashboard: «Duyệt». Mở lại Notepad.

**Nói:**

> Với ứng dụng, phụ huynh chọn tệp chương trình. Trình duyệt tự tính mã băm SHA-256 ngay trên máy, không gửi tệp lên server. Em lấy Notepad làm ví dụ và chuyển sang chặn.
>
> Bé mở Notepad. Sau khoảng hai giây, chương trình bị đóng, kèm cửa sổ giải thích vì sao bị chặn và ai đặt luật.
>
> Nếu bé đổi tên tệp thì sao? Đây cũng là Notepad, nhưng tên là game chấm exe. Phần mềm vẫn nhận ra, vì nó so mã băm chứ không chỉ so tên.
>
> Thấy bị chặn nhầm, bé bấm xin mở ngay. Phụ huynh duyệt, và Notepad dùng được trở lại.
>
> Ứng dụng còn được chia theo nhóm học tập, giải trí, trò chơi. Mỗi nhóm có khung giờ và số phút riêng.

## Cảnh 6. Lọc web bằng DNS (5:15–6:40)

**Làm:**

1. Dashboard «Lọc web»: chỉ vào các danh mục, dòng SafeSearch, danh sách ngoại lệ.
2. Máy của bé: mở `khanacademy.org` (vào được), rồi `facebook.com` (bị chặn, có cửa sổ giải thích).
3. PowerShell:
   ```powershell
   nslookup facebook.com 127.0.0.1
   nslookup www.google.com 127.0.0.1
   ```
4. Wireshark: mở tệp đã bắt, lọc `udp.port == 53`, chỉ vào dòng hỏi và dòng «No such name».

**Nói:**

> Phần lọc web gắn trực tiếp với môn học. Phụ huynh chọn chặn, hạn chế hoặc cho phép theo từng danh mục. Với bé 10 tuổi, mạng xã hội bị chặn sẵn.
>
> Trang học tập Khan Academy vào bình thường. Còn Facebook thì không mở được, và bé thấy ngay lý do.
>
> Bên dưới, trình duyệt phải hỏi DNS trước khi mở trang. Câu hỏi đó tới agent ở địa chỉ 127.0.0.1. Tên miền bị cấm thì agent trả lời là không tồn tại. Tên miền được phép thì agent hỏi tiếp DNS bên ngoài.
>
> Đây là gói tin nhóm em đã bắt bằng máy thử: một dòng hỏi Facebook, một dòng trả lời «No such name».
>
> Với Google, agent trả về địa chỉ của SafeSearch, nên kết quả tìm kiếm luôn được lọc.
>
> Cách này không giải mã HTTPS, nên phần mềm không đọc được nội dung bé xem.

## Cảnh 7. Khóa máy từ xa (6:40–7:25)

**Làm:**

1. «Điều khiển từ xa»: chỉ vào máy đang «online». Bấm «Khóa máy ngay». Quay cả hai màn hình trong **một cú máy, không cắt**, để thấy độ trễ thật.
2. Trên màn hình khóa, bấm «Xin mở khóa», nhập lý do, gửi. Dashboard: «Duyệt».
3. Bấm «Cộng thêm giờ» 15 phút, chỉ vào hạn mức mới trên máy của bé.

**Nói:**

> Khi cần, phụ huynh khóa máy từ xa. Em bấm khóa, và máy của bé khóa gần như ngay lập tức nhờ kết nối WebSocket.
>
> Lần này phụ huynh khóa chứ không phải hết giờ, nên bé gửi yêu cầu xin mở khóa. Phụ huynh duyệt là máy mở.
>
> Phụ huynh cũng cộng hoặc giảm giờ được từ xa. Các lệnh này đều được ghi nhật ký và bé xem lại được. Dashboard dùng được trên trình duyệt điện thoại, không cần cài thêm gì.

## Cảnh 8. Báo cáo và quyền riêng tư (7:25–8:15)

**Làm:**

1. Cổng 8000, bé Bình → «Báo cáo»: chỉ vào tên miền bị chặn vừa thử.
2. Cổng 8001 (cửa sổ ẩn danh), bé An → «Tổng quan» và «Báo cáo» với biểu đồ 7 ngày. **Ghi chữ «dữ liệu mẫu» lên hình.** Bấm «Xuất báo cáo CSV» và mở tệp.
3. Máy của bé: tab «Hôm nay em đã dùng gì» và «Nhật ký luật».
4. Dashboard: chỉ vào nút «Xóa toàn bộ dữ liệu», **không bấm**.

**Nói:**

> Báo cáo cho biết bé dùng ứng dụng nào, bao lâu, và trang nào bị chặn. Để thấy đủ một tuần, em mở tài khoản dữ liệu mẫu. Báo cáo xuất được ra tệp CSV.
>
> Phần mềm chỉ lưu tên ứng dụng, số phút và tên miền. Không chụp màn hình, không đọc tin nhắn, không lưu địa chỉ đầy đủ của trang web.
>
> Bé cũng xem được báo cáo của mình và lịch sử đổi luật. Dữ liệu tự xóa sau 90 ngày, hoặc phụ huynh xóa bất cứ lúc nào.

## Cảnh 9. Chống vượt rào và chạy khi mất mạng (8:15–9:30)

**Làm:**

1. Máy của bé, PowerShell thường (không phải Administrator): `sc.exe query OGKService` để thấy RUNNING, rồi `sc.exe stop OGKService` để thấy «Access is denied».
2. PowerShell quyền Administrator: `Set-Date (Get-Date).AddHours(-3)`. Chỉ vào số phút đã dùng không giảm. Chờ tối đa 1 phút (tua nhanh) tới khi dashboard hiện cảnh báo chỉnh giờ. Quay xong bật lại giờ tự động.
3. Ngắt mạng máy của bé bằng lệnh trên máy phụ huynh:
   ```bash
   virsh -c qemu:///system domif-setlink win11-iot-enterprise 52:54:00:de:82:ea down
   ```
4. Máy của bé: `nslookup facebook.com 127.0.0.1` vẫn bị chặn. Dashboard: «Cộng thêm giờ» 5 phút.
5. Nối lại mạng bằng lệnh trên, đổi `down` thành `up`. Chờ tối đa 20 giây: hạn mức tăng 5 phút, «Hàng đợi sự kiện» về 0.

**Nói:**

> Trẻ có thể thử vượt rào. Agent chạy như một dịch vụ Windows, nên tài khoản thường không dừng được.
>
> Em thử lùi đồng hồ máy ba giờ. Số phút đã dùng không giảm, vì agent đếm bằng đồng hồ đơn điệu, không theo giờ Windows. Phụ huynh còn nhận được cảnh báo.
>
> Tiếp theo em ngắt mạng. Luật đã lưu trên máy nên Facebook vẫn bị chặn và thời gian vẫn được đếm. Trong lúc đó, phụ huynh cộng thêm 5 phút.
>
> Khi có mạng lại, agent tự nối với server, nhận đúng 5 phút đó và gửi bù những gì đã ghi.
>
> Nhóm em cũng thử tắt hẳn server 3 phút. Luật vẫn áp dụng, và agent nối lại sau khoảng 2 giây khi server chạy.

## Cảnh 10. Kết quả, ưu điểm và giới hạn (9:30–10:30)

**Làm:**

1. 25 giây đầu: hiện ảnh `docs/BaoCao/G_pytest_tren_windows.png`, sau đó là bảng đo hiệu năng ở mục M4 của `BaoCao_KiemThu_KyThuatMang.docx`.
2. 20 giây tiếp: một trang chữ gồm năm ý «Minh bạch · Có đối thoại · Phản hồi nhanh · Chạy khi mất mạng · Ít dữ liệu».
3. 15 giây cuối: một trang chữ «Giới hạn» gồm «Truy cập bằng địa chỉ IP», «VPN», «Mới thử trên một máy ảo».

**Nói:**

> Nhóm em có 190 kiểm thử tự động, đều đạt trên Linux. Trên Windows, 184 đạt và 6 được bỏ qua do khác môi trường. Trong máy ảo Windows 11, luật mới có hiệu lực sau khoảng 0,1 giây, còn đề yêu cầu trong 60 giây.
>
> Ứng dụng có năm điểm mạnh: minh bạch với trẻ, có kênh để trẻ lên tiếng, phản hồi nhanh, vẫn chạy khi mất mạng, và lưu rất ít dữ liệu.
>
> Nhóm em cũng nói rõ giới hạn. Lọc bằng DNS không chặn được truy cập thẳng bằng địa chỉ IP, và VPN có thể vượt qua. Nhóm mới thử trên một máy ảo. Hướng tiếp theo là dùng Windows Filtering Platform để chặn sâu hơn.

## Cảnh 11. Kết (10:30–10:40)

**Làm:** Trang cuối: tên ba thành viên, địa chỉ mã nguồn, chữ «Cảm ơn thầy cô đã theo dõi».

**Nói:**

> Đó là «Người Bạn Đồng Hành». Cảm ơn thầy cô và các bạn đã theo dõi.

---

## Khi dựng và đăng video

- Ghi chữ «tua nhanh» ở mọi đoạn tua, để người xem không hiểu nhầm độ trễ.
- Xem lại xem có lộ email thật, mật khẩu hay thông báo riêng không.
- Kiểm tra tổng thời lượng nằm trong 8–12 phút.
- Đăng YouTube ở chế độ «Không công khai» (Unlisted) hoặc «Công khai», mở thử bằng cửa sổ ẩn danh, rồi dán link vào trang bìa báo cáo.

**Nếu video quá dài**, cắt theo thứ tự: bước 3 của cảnh 7, bước 2 của cảnh 9, câu cuối của cảnh 5.

**Nếu có sự cố khi quay**

| Hiện tượng | Cách xử lý |
| --- | --- |
| Facebook vẫn mở được | Xem «Máy của em» có ghi «Đang bật (DNS 127.0.0.1:53)» không. Chạy `ipconfig /flushdns`, đóng hẳn trình duyệt rồi mở lại. |
| Máy của bé không thấy server | Kiểm tra địa chỉ IP và cổng 8000 trên tường lửa máy phụ huynh. |
| Máy khóa ngoài ý muốn | Đặt lại giới hạn 300 phút, bấm «Mở khóa», kiểm tra giờ quay còn trong 06:00–21:00. |
| Máy của bé mất mạng sau khi quay | PowerShell quyền Administrator: `.\scripts\ogk_service.ps1 -Action stop` |
