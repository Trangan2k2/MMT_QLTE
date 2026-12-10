# Người Bạn Đồng Hành — server và dashboard

## Chạy thử
```
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Mở `http://localhost:8000`, tạo tài khoản phụ huynh, thêm bé, vào «Hồ sơ & Độ tuổi» để lấy mã ghép đôi.
Dùng HTTPS thật (reverse proxy hoặc `--ssl-keyfile/--ssl-certfile`) và đặt `OGK_SECURE=1` khi triển khai.
Khóa ký chính sách tự sinh ở `ogk_ed25519.pem` lần chạy đầu. Giữ file này bí mật.

Biến môi trường: `OGK_DB`, `OGK_KEY`, `OGK_TZ_HOURS` (mặc định 7), `OGK_SECURE`.

## Demo hai người (phụ huynh và bé)
1. Máy phụ huynh chạy server (`--host 0.0.0.0 --port 8000`). Xem IP bằng `ipconfig` (dòng IPv4).
2. Phụ huynh: vào `http://localhost:8000`, tạo tài khoản, thêm bé, thêm vài ứng dụng ở tab «Ứng dụng & Khung giờ», rồi tạo mã ở tab «Hồ sơ & Độ tuổi».
3. Bé: trên máy khác cùng mạng mở `http://<IPv4 máy phụ huynh>:8000/kid`, nhập mã, tick đồng ý.
4. Bé gửi yêu cầu hoặc bấm «Ghi nhận» ở mục mô phỏng. Phụ huynh duyệt, cộng giờ hoặc khóa máy, trang của bé tự cập nhật sau vài giây.

Windows Firewall có thể hỏi cho phép Python truy cập mạng: chọn Allow (mạng riêng). Wi-Fi công cộng hoặc của trường thường chặn
các máy nói chuyện với nhau, khi đó dùng điểm phát Wi-Fi từ điện thoại.

## Kiểm thử
`python -m pytest tests`

## API cho agent (Bearer token cấp lúc ghép đôi)
| Endpoint | Việc |
|---|---|
| POST /api/device/enroll | Ghép đôi bằng mã 8 ký tự, trả token và khóa công khai Ed25519 |
| POST /api/device/heartbeat | Mỗi 60 giây, nhận lệnh đang chờ, gửi ack |
| GET /api/device/policy | Chính sách đã ký Ed25519 trên JSON chuẩn hóa (khóa sắp xếp, không khoảng trắng) |
| POST /api/device/events | Lô tối đa 200 sự kiện, trùng `event_id` bị bỏ qua |
| POST /api/device/requests | Bé xin thêm giờ hoặc xin mở app |
| GET /api/device/me/report, /me/audit | Bé tự xem báo cáo và nhật ký đổi luật |
| WS /ws/device | Lệnh khẩn đẩy tới agent, agent gửi `{"ack": id}` |

`subject` của sự kiện chỉ nhận tên file hoặc tên miền, URL đầy đủ bị từ chối (NT2).

## Chưa làm trong bản này
2FA (TOTP), phần mềm agent thật trên Windows (trang `/kid` đóng vai agent để demo), chữ ký nhà phát hành của app,
đẩy yêu cầu đã duyệt qua WebSocket (hiện đi qua heartbeat), tách bảng catalog tên miền và app.
