# Hướng dẫn test OGK

Cần hai máy cùng mạng Wi-Fi:

- **Máy A:** chạy server và ghi kết quả.
- **Máy B (Windows 10/11):** đóng vai máy của bé, chạy agent.

Danh sách đầy đủ các ca nằm ở [Kịch bản kiểm thử chức năng OGK](<Kịch bản kiểm thử chức năng OGK.md>). Tệp này chỉ hướng dẫn cách chuẩn bị, chạy và ghi kết quả.

## 1. Lấy mã mới

Làm trên cả hai máy, trong thư mục dự án:

```
git switch main
git pull
```

Trên máy B, **tắt hẳn agent cũ trước khi test**, nếu không bạn vẫn đang thử mã cũ (bước 3 tự làm việc này).

## 2. Máy A: chạy server

Bật `.venv` (Windows: `.\.venv\Scripts\Activate.ps1`, Linux: `source .venv/bin/activate`), rồi chạy:

```
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Mở `http://IP_MÁY_A:8000`, đăng nhập tài khoản phụ huynh. Trước khi test, đặt giới hạn 300 phút để máy B không bị khóa giữa chừng.

## 3. Máy B: test mất mạng (ca A3)

Dùng **PowerShell mở bằng «Run as administrator»**, không dùng MSYS2 hay Git Bash. Nếu chưa có `.venv`, tạo một lần:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r agent\requirements.txt
```

Chạy test, mất khoảng 7–10 phút:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\test_a3.ps1 -Server http://IP_MÁY_A:8000
```

Làm theo các dòng `[LÀM]`. `youtube.com` phải đang bị chặn trong «Lọc web». Kết quả nằm trong tệp `a3_ket_qua_*.txt` ở thư mục dự án.

Script không đọc giao diện. Muốn chấm A3 là Đạt, bạn cần xem thêm «Máy của em» có ghi «Đang bật (DNS 127.0.0.1:53)» khi agent đang chạy.

## 4. Máy B: test nút «Xin thêm giờ» (ca B2)

1. Bật agent trong PowerShell quyền Administrator: `.\.venv\Scripts\python.exe -m agent.start --server http://IP_MÁY_A:8000`
2. Trên dashboard, đặt giới hạn thấp hơn số phút đã dùng khoảng 5 phút. Chờ máy B khóa.
3. Bấm «Xin thêm giờ / Gửi lời nhắn cho bố mẹ». Ô số phút và lý do phải hiện **ngay trên màn hình khóa**, gõ được chữ.
4. Nhập 15 phút và lý do, bấm «Gửi». Phải thấy «Đã gửi yêu cầu».
5. Dashboard: «Yêu cầu» → «Duyệt». Máy B phải tự mở khóa.

Thử thêm một lần: mở sẵn hộp thoại xin mở ứng dụng ở «Máy của em» rồi để máy khóa. Hộp thoại phải tự đóng và nút trên màn hình khóa vẫn bấm được.

## 5. Máy A: ghi kết quả

Mở một cửa sổ dòng lệnh khác:

```
python scripts/kiem_thu.py
```

Trang mở trong trình duyệt. Bấm Đạt, Không đạt hoặc Chưa thử, kết quả tự lưu vào tệp kịch bản. Nếu Không đạt, ghi ngắn điều đã xảy ra vào ô ghi chú và chụp ảnh. Chỉ ghi trên một máy để kết quả không bị tách làm hai bản.

## Khi gặp sự cố

| Hiện tượng | Cách xử lý |
| --- | --- |
| Máy B mất mạng, báo `ERR_NAME_NOT_RESOLVED` | Chạy các lệnh khôi phục ở dưới |
| Máy B bị khóa trong lúc chạy `test_a3.ps1` | Tăng giới hạn, bấm «Mở khóa», rồi chạy lại từ đầu. Khi khóa, agent chặn gần như mọi trang nên kết quả lần đó không dùng được |
| Báo `.scriptstest_a3.ps1 does not exist` | Đang ở MSYS2 hoặc Git Bash. Mở PowerShell |
| Máy B không vào được máy A | Mở cổng TCP 8000 trên tường lửa máy A |
| Trang ghi kết quả báo «Chưa lưu» | Kiểm tra cửa sổ `kiem_thu.py` còn chạy, tải lại trang rồi chọn lại |

Khôi phục mạng trên máy B, trong PowerShell quyền Administrator:

```powershell
Stop-Service OGKService -ErrorAction SilentlyContinue
Get-NetTCPConnection -LocalPort 47831 -State Listen -ErrorAction SilentlyContinue |
  ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
powershell -ExecutionPolicy Bypass -File .\scripts\ogk_service.ps1 -Action stop
```

Khi báo lỗi, gửi kèm: mã ca, ảnh màn hình, tệp `a3_ket_qua_*.txt` nếu có, và chữ trong cửa sổ chạy agent.

## Kiểm thử bổ sung trên Windows (bản 28/12/2026)

Các chức năng dưới đây mới chỉ đạt kiểm thử tự động trên Linux. Chạy lại trên máy B rồi ghi kết quả vào báo cáo.

| Việc cần thử | Cách làm | Kết quả mong đợi |
| --- | --- | --- |
| Bộ kiểm thử | `python -m pytest -q tests` | Không có lỗi; vài trường hợp bị bỏ qua là bình thường |
| Tạm nghỉ | Dashboard → «Điều khiển từ xa» → «Tạm nghỉ 2 giờ». Mở `facebook.com` và một ứng dụng đang bị chặn | Cả hai mở được; «Máy của em» ghi còn bao nhiêu phút |
| Kết thúc tạm nghỉ | Bấm «Kết thúc tạm nghỉ», đóng trình duyệt rồi mở lại `facebook.com` | Bị chặn trở lại, có trong «Nhật ký luật» |
| Nhắc nghỉ mắt | Dùng máy liên tục 20 phút | Cửa sổ đếm ngược 20 giây hiện ra, tự đóng |
| Gỡ với mật khẩu sai | PowerShell quyền Administrator: `.\scripts\ogk_service.ps1 -Action uninstall`, nhập sai 3 lần | Báo lỗi, service vẫn chạy, dashboard ghi nhật ký |
| Gỡ với mật khẩu đúng | Chạy lại lệnh trên, nhập đúng | Service bị gỡ, máy vẫn vào mạng, dashboard báo «Agent đã được gỡ cài đặt» |
