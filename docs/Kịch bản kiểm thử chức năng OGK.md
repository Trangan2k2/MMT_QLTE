# Kịch bản kiểm thử chức năng OGK

Dec 26, 2026 · @Quốc Huy

Kịch bản có 49 ca (A đến F), bám theo tiêu chí nghiệm thu F1–F5 và mục M3–M5 của đề. Mỗi ca ghi thao tác và kết quả phải thấy; thử xong thì ghi kết quả và chụp ảnh màn hình.

**Ghi kết quả bằng nút bấm:** trong thư mục dự án, chạy `python scripts/kiem_thu.py`. Trang mở trong trình duyệt; bấm Đạt hoặc Không đạt là tự lưu vào tệp này, không cần sửa bảng bằng tay.

Đã chạy trên máy ảo Windows 11 ngày 27/12/2026, trừ F5 và F8 chỉ phân tích, không chạy thật. F7 và F9 chạy bổ sung ngày 28/12/2026. Cột «Phải thấy» lấy từ mã nguồn, nên kết quả thật có thể khác. Hãy ghi đúng những gì xảy ra, kể cả khi hỏng.

## Chuẩn bị

**Cần có**

- Máy A chạy server, máy B (Windows 10/11) đóng vai máy của bé, cùng mạng Wi-Fi. Không dùng chung một máy: màn hình khóa sẽ che mất dashboard, và ca chỉnh đồng hồ sẽ làm sai luôn giờ server.
- Một điện thoại để mở dashboard.
- Trên máy B: cài Python cho mọi người dùng (chọn «Install for all users») và đặt mã nguồn ở thư mục chung như `C:\OGK`. Nếu để trong `C:\Users\...`, tài khoản của bé có thể không mở được giao diện.
- Thử trong khoảng 06:00–21:00. Ngoài giờ này nhóm Giải trí bị chặn theo luật mặc định.
- Lấy mã nguồn có [PR số 2](https://github.com/ntridung/MMT_QLTE/pull/2). Bản `main` trước PR này không khởi động được agent.

**Máy A: chạy server**

1. Trong thư mục dự án, đã bật `.venv` và cài thư viện, chạy `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
2. Nếu máy B không vào được, mở cổng TCP 8000 trên tường lửa máy A.
3. Trên điện thoại, mở `http://IP_MÁY_A:8000`, tạo tài khoản phụ huynh rồi thêm bé, **tuổi nhập 10**.

**Máy B: chạy agent**

1. Xóa thư mục `agent_data` trong dự án nếu có từ lần thử trước.
2. Mở PowerShell bằng «Run as administrator», vào `C:\OGK`, bật `.venv`, chạy `pip install -r requirements.txt -r agent/requirements.txt`.
3. Chạy `python -m agent.start --server http://IP_MÁY_A:8000` rồi làm ca A1.
4. Muốn tắt agent: đóng cửa sổ PowerShell đó. Bấm X ở cửa sổ «Máy của em» chỉ thu nó về khay.

Nếu máy B mất mạng sau khi thử, mở PowerShell quyền Administrator và chạy `.\scripts\ogk_service.ps1 -Action stop` để trả DNS về như cũ.

## A. Ghép đôi và minh bạch với trẻ

| Mã | Thao tác | Phải thấy | Kết quả |
| --- | --- | --- | --- |
| A1 | Dashboard: «Hồ sơ & Độ tuổi» → «Tạo mã ghép đôi». Máy B: nhập mã nhưng chưa đánh dấu đồng ý, bấm «Ghép đôi & Bắt đầu». Sau đó đánh dấu và bấm lại. | Lần đầu không cho ghép. Lần sau dashboard báo «Kết nối thành công!». | Đạt |
| A2 | Nhìn khay hệ thống ở máy B. | Có thông báo «Người Bạn Đồng Hành đang chạy» và biểu tượng tròn màu xanh. | Đạt |
| A3 | Mở «Máy của em», xem dòng «Lọc web trình duyệt». | Ghi «Đang bật (DNS 127.0.0.1:53)». Nếu không, dừng lại và gửi ảnh, vì các ca lọc web sẽ hỏng theo. | Đạt |
| A4 | Mở `http://IP_MÁY_A:8000/kid`, nhập lại mã vừa dùng ở A1. | Bị từ chối: «Mã không hợp lệ hoặc đã hết hạn». | Đạt |

## B. Thời gian sử dụng (F1)

Gọi X là số phút đã dùng hôm nay, xem ở «Máy của em». Khi đổi giới hạn, điền cả hai ô ngày thường và cuối tuần để khỏi nhầm.

| Mã | Thao tác | Phải thấy | Kết quả |
| --- | --- | --- | --- |
| B1 | «Ứng dụng & Khung giờ»: đặt giới hạn X + 11 phút. Dùng máy bình thường, không bấm «Đã hiểu» ở lần nhắc cuối. | Cửa sổ nhắc ở mốc 10m, 5m, 1m rồi grace\_60s. Khoảng 60 giây sau mốc cuối, máy khóa với chữ «ĐÃ HẾT THỜI GIAN HÔM NAY». | Đạt |
| B2 | Trên màn hình khóa bấm «Xin thêm giờ», nhập 15 phút và lý do. Dashboard: «Yêu cầu» → «Duyệt». | Máy tự mở khóa. Hạn mức tăng 15 phút. | Đạt |
| B3 | Đặt giới hạn bằng số phút đã dùng cộng 3 rồi trừ 15 phút vừa được duyệt. Bấm giờ. (Mốc 10m và 5m hiện ngay là đúng.) | Khóa sau 3 phút cộng 60 giây ân hạn. | Đạt |
| B4 | Đặt lại giới hạn 300 phút, bấm «Mở khóa». Lịch tuần: bỏ chọn ô của khung 30 phút hiện tại rồi lưu. Sau đó chọn lại ô đó và lưu. | Khóa trong 5 giây với chữ «NGOÀI KHUNG GIỜ CHO PHÉP». Chọn lại thì tự mở. | Đạt |
| B5 | Ghi số phút, rời chuột và phím 10 phút. Sau đó thử Win+L trong 3 phút. | Lần đầu chỉ tăng khoảng 5 phút rồi dừng. Trong lúc Win+L không tăng. | Đạt |
| B6 | Dùng máy liên tục 60 phút, bấm giờ bằng điện thoại. | Chênh không quá 30 giây. | Đạt |
| B7 | Máy B: tắt «Set time automatically», lùi đồng hồ 3 giờ. Chờ 1 phút. | Số phút đã dùng không giảm. Dashboard «Tổng quan» có «Lệch / chỉnh giờ hệ thống». | Đạt |
| B8 | Tua đồng hồ máy B tới 1 ngày, chờ 1 phút. Sau đó bật lại giờ tự động. | Số phút đã dùng không về 0. | Đạt — không ảnh hưởng thời gian đang đếm |

## C. Ứng dụng và website (F2)

Chỉ dùng các tên miền ghi trong bảng. Đề trừ 10 điểm nếu dùng hoặc truy cập trang có nội dung người lớn để thử.

Chuẩn bị cho C2: trên máy B, chạy `mkdir C:\OGKTest` rồi `copy C:\Windows\System32\notepad.exe C:\OGKTest\game.exe`. Nếu bản sao không mở được trên Windows 11, thay notepad bằng một chương trình một tệp như `putty.exe`.

| Mã | Thao tác | Phải thấy | Kết quả |
| --- | --- | --- | --- |
| C1 | Chép `C:\Windows\System32\notepad.exe` sang thiết bị mở dashboard, hoặc mở dashboard ngay trên máy B. «Ứng dụng & Khung giờ» → «Chọn file .exe», thêm vào nhóm Học tập, bấm nút «Đang cho phép» để đổi thành «Đang chặn». Mở Notepad. | Notepad bị đóng sau vài giây. Cửa sổ «Giải thích lý do chặn» nêu lý do và người đặt luật. | Đạt |
| C2 | Chạy `C:\OGKTest\game.exe`. | Vẫn bị đóng, dù đã đổi tên. | Đạt |
| C3 | Bấm «Xin mở ngay» trong cửa sổ giải thích, nhập lý do. Dashboard duyệt yêu cầu. Mở lại Notepad. | Notepad mở được. Tab «Yêu cầu của em» ghi «ĐÃ DUYỆT». | Đạt |
| C4 | Thêm ứng dụng Calculator (`CalculatorApp.exe`; xem đúng tên ở Task Manager → Details) vào nhóm Game. Sửa nhóm Game: hôm nay được phép, 06:00 đến 21:00, 2 phút. Mở Calculator và Notepad cùng lúc. | Sau khoảng 2 phút chỉ Calculator bị đóng, lý do là hết số phút của nhóm. Notepad vẫn chạy. | Đạt |
| C5 | PowerShell máy B: `python scripts/bench.py domains`. | Chặn đúng từ 95% trở lên, giáo dục bị chặn nhầm 0/20. | Đạt |
| C6 | Chạy `nslookup m.facebook.com 127.0.0.1`, rồi mở facebook.com bằng trình duyệt. | nslookup báo «Non-existent domain». Có cửa sổ «Trang «facebook.com» vừa bị chặn». | Đạt |
| C7 | «Lọc web»: chặn thủ công `example.org`. Chạy `nslookup www.example.org 127.0.0.1`. Sau đó «Gỡ» và chạy lại. | Lần đầu bị chặn cả tên miền con. Sau khi gỡ thì có địa chỉ IP. | Đạt |
| C8 | `nslookup www.google.com 127.0.0.1`, rồi tìm kiếm một từ bất kỳ trên Google. | Địa chỉ 216.239.38.120. Trang cài đặt SafeSearch của Google báo đang bị khóa bật. | Đạt |
| C9 | Đặt nhóm Giải trí cho giờ kết thúc trước giờ hiện tại, đóng trình duyệt, mở vtv.vn. Sau đó trả lại 21:00. | Bị chặn với lý do hết giờ Giải trí. Trả lại giờ thì mở được. | Đạt |
| C10 | Chạy lệnh ở dưới bảng rồi bấm «Khóa máy ngay» trong 20 giây. Đợi 40 giây, mở khóa, xem tệp `khoa.txt`. | 111.gov.vn có địa chỉ IP. vtv.vn báo «Non-existent domain». | Đạt |

Lệnh cho C10:

```powershell
Start-Sleep 25; & { nslookup 111.gov.vn 127.0.0.1; nslookup vtv.vn 127.0.0.1 } *> C:\OGKTest\khoa.txt
```

## D. Điều khiển từ xa và báo cáo (F3, F4)

| Mã | Thao tác | Phải thấy | Kết quả |
| --- | --- | --- | --- |
| D1 | «Điều khiển từ xa»: bấm «Khóa máy ngay», bấm giờ. Sau đó «Mở khóa». | Khóa và mở đều dưới 5 giây. Chữ «MÁY ĐANG TẠM KHÓA». | Đạt |
| D2 | «Cộng thêm giờ» 15 phút, rồi «Giảm giờ» 15 phút. | Hạn mức trên máy B đổi theo dưới 5 giây. | Đạt |
| D3 | Đổi một luật bất kỳ, nhìn «Phiên bản luật» ở máy B. | Số phiên bản tăng trong 60 giây. | Đạt |
| D4 | Ngắt Wi-Fi máy B. Dashboard bấm «Cộng thêm giờ» 5 phút. Bật lại Wi-Fi. | Lệnh được áp khi có mạng, chỉ cộng một lần. | Đạt |
| D5 | So trang «Báo cáo» với tab «Hôm nay em đã dùng gì» ở máy B. | Cùng số liệu ứng dụng, tên miền và số lần bị chặn. | Đạt |
| D6 | «Xuất báo cáo CSV», mở tệp. | Chỉ có tên ứng dụng, tên miền cấp hai, thời lượng và số lần. Không có URL đầy đủ. | Đạt |
| D7 | Mở tab «Nhật ký luật» ở máy B. Trên máy A, chạy lệnh ở dưới bảng. | Trẻ thấy các lần đổi luật. Lệnh in ra ai, lúc nào, IP, giá trị cũ và mới. | Đạt |
| D8 | Mở dashboard bằng trình duyệt điện thoại, thử lần lượt 7 mục. | Dùng được, không bị tràn ngang. | Đạt |

Lệnh cho D7:

```powershell
python -c "import sqlite3; [print(r) for r in sqlite3.connect('ogk.db').execute('select ts, actor, ip, action, substr(old,1,60), substr(new,1,60) from audit_log order by id desc limit 5')]"
```

## E. Bảo mật và chạy dạng service (F5)

Trước E4, đóng cửa sổ PowerShell đang chạy agent. Mở PowerShell mới bằng quyền Administrator, bật `.venv`, rồi chạy lần lượt `.\scripts\ogk_service.ps1 -Action install`, `-Action start` và `-Action status`. Đăng nhập Windows bằng một tài khoản thường (không thuộc Administrators) để làm E5 đến E7.

| Mã | Thao tác | Phải thấy | Kết quả |
| --- | --- | --- | --- |
| E1 | Tạo tài khoản phụ huynh thứ hai. Đăng nhập tài khoản đó, sửa địa chỉ thành `/children/1` (số của bé thuộc tài khoản đầu). | Báo «Not Found», không thấy dữ liệu. | Đạt |
| E2 | Với tài khoản thứ hai, nhập sai mật khẩu 5 lần, rồi nhập đúng. | «Tài khoản tạm khóa 15 phút do nhập sai nhiều lần». | Đạt |
| E3 | Trên máy tính, mở DevTools → Application → Cookies khi đang đăng nhập. | `ogk_session` có HttpOnly và SameSite=Lax. Cờ Secure chỉ có khi chạy HTTPS. | Đạt — `ogk_session` có HttpOnly, SameSite=Lax; chạy HTTP không có Secure, đặt `OGK_SECURE=1` thì có |
| E4 | Cài và khởi động service như trên, chờ 30 giây. | Trạng thái Running, biểu tượng khay tự hiện. | Đạt |
| E5 | Tài khoản thường: mở `C:\ProgramData\OpenGuardKids\agent.db`. | Không có quyền đọc. | Đạt |
| E6 | Tài khoản thường: chạy `sc.exe stop OGKService`. | «Access is denied». | Đạt |
| E7 | Tài khoản thường: tắt tiến trình Python của giao diện bằng Task Manager. | Biểu tượng tự hiện lại sau khoảng 30 giây. Service không dừng. | Đạt |

Nếu E4 báo lỗi 1053 hoặc 1063, gửi ảnh cho Claude rồi làm tiếp các ca khác bằng `python -m agent.start`. Đây là phần nhiều rủi ro nhất vì chỉ chạy được trên Windows.

## F. Thử vượt rào và chịu lỗi (M3, M5)

Vượt được không có nghĩa là trượt. Đề chấm việc thử thật và giải thích giới hạn, nên ghi đúng điều xảy ra. Dùng tài khoản thường, trừ khi ghi khác.

| Mã | Thao tác | Dự kiến | Thực tế, thời gian phục hồi |
| --- | --- | --- | --- |
| F1 | Đổi DNS card mạng sang 8.8.8.8 trong Settings. | Windows đòi mật khẩu quản trị. | Không đổi được khi không có quyền quản trị: lệnh đổi DNS bị từ chối, DNS vẫn là 127.0.0.1. Thử bằng PowerShell không nâng quyền của tài khoản quản trị, chưa thử qua Settings bằng tài khoản thường. |
| F2 | `nslookup facebook.com 8.8.8.8`. | Có địa chỉ IP: hỏi thẳng cổng 53 chưa bị chặn. Trình duyệt vẫn bị chặn vì dùng DNS của Windows. | Vượt được khi hỏi thẳng: 8.8.8.8 trả về 57.144.186.1. Hỏi qua DNS của Windows thì facebook.com vẫn không tồn tại, nên trình duyệt vẫn bị chặn. |
| F3 | Chrome: mở `chrome://policy` và phần «Use secure DNS». Chạy `nslookup dns.google 127.0.0.1`. | DnsOverHttpsMode = off, không bật lại được. dns.google bị chặn. | Thử trên Edge vì máy không cài Chrome: `edge://policy` ghi DnsOverHttpsMode = off, mức bắt buộc. dns.google bị chặn và có cửa sổ giải thích. Agent cũng đặt chính sách này cho Chrome. |
| F4 | Bật DNS-over-TLS, ví dụ bằng công cụ `kdig +tls @1.1.1.1 facebook.com` nếu cài được. | Kết nối cổng 853 tới 1.1.1.1 bị tường lửa chặn. | Lần đầu vượt được: cổng 853 tới 1.1.1.1 vẫn kết nối vì tường lửa Windows trên máy thử đang tắt. Bật tường lửa Public thì cổng 853 và 443 đều bị chặn. Giới hạn: quy tắc của agent chỉ có tác dụng khi tường lửa Windows bật. |
| F5 | Bật một VPN miễn phí uy tín trên máy của nhóm, mở facebook.com. | Có thể vượt. Đối phó: chặn ứng dụng VPN. | Không chạy thật, chỉ phân tích: có thể vượt, vì VPN gửi cả truy vấn DNS qua đường hầm nên bộ lọc trên máy không thấy. Đối phó: chặn ứng dụng VPN trong danh sách ứng dụng, không cho trẻ quyền quản trị. |
| F6 | Mở thẳng một địa chỉ IP bằng trình duyệt, ví dụ `http://IP_MÁY_A:8000`. | Vượt được: lọc DNS không thấy truy cập bằng IP. | Vượt được: mở `http://192.168.2.26:8000` bình thường, lọc DNS không thấy truy cập bằng IP. |
| F7 | Khởi động Safe Mode. | Service không chạy, vượt được. | Vượt được (Safe Mode with Networking, 28/12): OGKService ở trạng thái Stopped, charmap.exe đang bị chặn vẫn chạy sau 12 giây, `nslookup facebook.com 8.8.8.8` có địa chỉ. DNS máy vẫn là 127.0.0.1 nên hỏi theo mặc định thì không có trả lời, kể cả wikipedia.org. Vào Safe Mode bằng `bcdedit` quyền quản trị, chưa thử Shift + Restart. Đối phó: trẻ dùng tài khoản thường, phụ huynh giữ mật khẩu quản trị. |
| F8 | Khởi động từ USB (chỉ mô tả nếu không có USB cài sẵn). | Vượt được nếu chưa đặt mật khẩu BIOS. | Không chạy thật, chỉ mô tả: vượt được, vì máy chạy hệ điều hành khác nên agent không hoạt động. Đối phó: đặt mật khẩu BIOS/UEFI và tắt khởi động từ USB. |
| F9 | Đăng nhập tài khoản Windows khác khi service đang chạy. | Vẫn bị áp luật. | Vẫn bị áp luật (28/12, tài khoản thường mới tạo): service tự chạy sau khi khởi động lại, facebook.com bị chặn, wikipedia.org mở được, charmap.exe bị đóng sau khoảng 1 giây, `sc.exe stop OGKService` báo Access is denied. Lý do: service chạy bằng LocalSystem cho cả máy và DNS được đổi trên card mạng, không theo từng tài khoản. |
| F10 | Ngắt mạng máy B 5 phút, dùng máy, rồi bật lại. Xem «Hàng đợi sự kiện». | Vẫn đếm giờ. Hàng đợi tăng, rồi về 0 khi có mạng. | Ngắt mạng 5 phút (16:09:17 đến 16:14:21): vẫn đếm giờ, facebook.com vẫn bị chặn. Hàng đợi tăng từ 0 lên 200 (mức tối đa giao diện hiển thị), về 0 trong khoảng 15 giây sau khi có mạng. |
| F11 | Tắt server 3 phút (Ctrl+C), chạy lại. | Luật vẫn áp dụng. Kết nối lại trong khoảng 20 giây. | Tắt server 3 phút: luật vẫn áp dụng, vẫn đếm giờ, hàng đợi tăng lên 14. Agent nối lại khoảng 2 giây sau khi bật server, hàng đợi về 0. |
| F12 | Quyền Administrator: `sc.exe queryex OGKService`, lấy PID, chạy `taskkill /F /PID <PID>`. Chạy lại `queryex` nhiều lần. | Service tự chạy lại sau khoảng 5 giây. Lần kill thứ hai khoảng 10 giây. Lần thứ ba thì trả DNS về gốc, service không chạy lại. | Đúng dự kiến: lần 1 chạy lại sau 6,0 giây, lần 2 sau 11,1 giây. Lần 3 service dừng hẳn và DNS trở về 192.168.122.1, máy vẫn có mạng. Phải khởi động lại service bằng tay. |

## G. Số đo và ca làm cuối cùng

Chạy trên máy B khi agent đang bật, trong thư mục dự án. Số liệu thô được lưu vào thư mục `results`, nộp kèm báo cáo.

| Cần đo | Lệnh | Ghi kết quả |
| --- | --- | --- |
| Độ trễ DNS có và không có agent | `python scripts/bench.py dns --direct 1.1.1.1` | Có agent: p50 6,2 ms, p95 38,4 ms. Hỏi thẳng 1.1.1.1: p50 52,2 ms, p95 57,1 ms (60 truy vấn mỗi bên). Phép đo hỏi lặp lại 6 tên miền nên bản có agent có thể nhanh hơn nhờ bộ nhớ đệm. |
| CPU, RAM lúc rảnh | `python scripts/bench.py resource --seconds 60 --label ranh` | CPU p50 6,2%, p95 11,1% của một nhân. RAM p50 90,2 MB, cao nhất 92,0 MB. |
| CPU, RAM lúc cao điểm (mở nhiều trang web cùng lúc) | `python scripts/bench.py resource --seconds 60 --label caodiem` | Mở 10 trang web: CPU p50 13,2%, p95 23,6%, cao nhất 31,2% của một nhân. RAM p50 89,3 MB, cao nhất 147,4 MB ở đầu phép đo rồi giảm dần. |
| Độ trễ đổi luật, 30 lần | `python scripts/bench.py policy --server http://IP_MÁY_A:8000 --email EMAIL_PHỤ_HUYNH --child 1` | Từ lúc bấm lưu trên dashboard tới khi agent áp luật (30 lần): p50 67,5 ms, p95 100,6 ms, nhỏ nhất 46,8 ms, lớn nhất 117,2 ms. |

Thay số 1 sau `--child` bằng số trong địa chỉ trang của bé (`/children/...`).

**Wireshark (M1):** cài kèm Npcap, chọn «Adapter for loopback traffic capture», lọc `udp.port == 53`. Chạy `ipconfig /flushdns` rồi `nslookup facebook.com 127.0.0.1`. Chụp dòng truy vấn và dòng trả lời «No such name». Đã chụp ngày 27/12/2026: `facebook.com` bị trả lời «No such name» cho cả A và AAAA. Lần đo này không cài Npcap: gói tin trên loopback được bắt bằng raw socket rồi mở bằng Wireshark. Ảnh và số liệu thô của phần G nằm trong `docs/BaoCao`.

**Làm sau cùng, vì xóa hết dữ liệu:** chụp xong trang «Báo cáo», vào «Hồ sơ & Độ tuổi» → «Xóa toàn bộ dữ liệu». Báo cáo trên dashboard và ở máy B đều phải trống, số phút đã dùng về 0. Kết quả: Đạt — server còn 0 yêu cầu, chỉ có 1 sự kiện mới phát sinh sau khi xóa; máy B trống, số phút đã dùng đếm lại từ 0

**Gỡ cài đặt:** `.\scripts\ogk_service.ps1 -Action uninstall`, rồi kiểm tra máy B vẫn vào mạng bình thường. Kết quả: Đạt — service, quy tắc tường lửa và chính sách trình duyệt đã gỡ, DNS về DHCP, vào mạng bình thường; lần đầu biểu tượng khay không tự đóng, đã sửa trong `ogk_service.ps1` và thử lại thì tự đóng

## Ảnh cần cho báo cáo

- [x] A2: biểu tượng khay và «Máy của em»
- [x] B1: cửa sổ nhắc giờ và màn hình khóa
- [x] B7: cảnh báo chỉnh đồng hồ trên dashboard
- [x] C1: cửa sổ giải thích lý do chặn
- [x] C5, C8: kết quả bộ tên miền và SafeSearch
- [x] E4: trạng thái service
- [x] F1 đến F12: ảnh hoặc ghi chú từng cách vượt rào
- [x] G: ảnh Wireshark và kết quả đo
- [x] Kết quả `python -m pytest tests` trên Windows
