# Khai báo sử dụng công cụ AI (AI_USAGE.md)

| Thành phần                  | Công cụ sử dụng     | Mục đích                                                                                                           | Cách kiểm chứng                                                            |
| --------------------------- | ------------------- | ------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------- |
| Khung dự án ban đầu | Google Antigravity | Tạo khung phát triển ứng dụng và cấu trúc thư mục | *(nhóm điền)* |
| Server & Dashboard (`app/`) | Trợ lý lập trình AI | Khung FastAPI, SQLAlchemy, giao diện Jinja2, kiểm tra bảo mật                                                      | Chạy kiểm thử tự động `pytest` và kiểm thử thủ công trên trình duyệt       |
| Windows Agent (`agent/`)    | Trợ lý lập trình AI | DNS Proxy UDP (`127.0.0.1:53`), App Controller (`psutil` + SHA-256), ScreenTime (`monotonic`), LocalStore, Tray UI | Unit test & Integration test (`tests/test_agent.py`, `tests/test_flow.py`) |
| Tài liệu (`docs/`)          | Trợ lý lập trình AI | Soạn khung `PRIVACY.md`, `THREATMODEL.md`                                                                          | Nhóm tự rà soát đối chiếu với mã nguồn thực tế                             |
| Tìm hiểu đồ án | Google Antigravity | Tạo đồ thị (graph) để nhóm hiểu bản chất đồ án | *(nhóm điền)* |
| Video demo | Claude | Biên tập video và lồng tiếng | *(nhóm điền)* |

## Nhật ký theo từng lần dùng

Các lần dùng AI trước 26/12/2026 do nhóm bổ sung từ lịch sử trò chuyện của mình.

| Ngày | Công cụ | Yêu cầu | Kết quả AI trả về | Cách kiểm chứng | Nhóm đã xem lại |
|---|---|---|---|---|---|
| 10/12/2026 | Google Antigravity | Tạo khung phát triển ứng dụng và cấu trúc thư mục | Khung ứng dụng và cấu trúc thư mục ban đầu | *(nhóm điền)* | *(nhóm điền)* |
| 26/12/2026 | Claude (Opus 5.6) | Đối chiếu đồ án với đề, lập kế hoạch 2 ngày | Danh sách chỗ lệch đề, kế hoạch | Chạy 86 kiểm thử có sẵn, tái hiện lỗi tua đồng hồ bằng script | *(nhóm điền)* |
| 26/12/2026 | Claude (Opus 5.6) | Sửa các chỗ lệch đề | Mã nguồn: đồng hồ tin cậy, biểu tượng khay, `win_service.py`, ghim CA, AES-GCM, ACL, vai trò admin, `bench.py`; 21 kiểm thử mới | 107/107 kiểm thử trên Linux; chạy thật server HTTPS và agent trên Linux. **Chưa kiểm chứng trên Windows** | *(nhóm điền)* |
| 26/12/2026 | Claude (Opus 5.6) | Viết nháp báo cáo Word | Bản nháp báo cáo, sơ đồ, ảnh chụp giao diện | Đối chiếu với mã nguồn | *(nhóm điền)* |
| 26/12/2026 | Claude (Opus 5.6) | Soạn kịch bản kiểm thử chức năng | Kịch bản kiểm thử; phát hiện và sửa 2 lỗi: agent không khởi động được sau khi gộp nhánh, cửa sổ nhắc giờ giữ chân màn hình khóa | Tái hiện từng lỗi trước khi sửa, 123/123 kiểm thử trên Linux | *(nhóm điền)* |
| 28/12/2026 | Claude (Opus 5.6) | Chấm thử đồ án theo đề, sửa ba lỗi, thêm ba chức năng, hoàn thiện hồ sơ | Sửa giờ của sự kiện, kiểm tra chữ ký luật đã lưu và việc mở trùng giao diện; thêm gỡ cài đặt bằng mật khẩu, tạm nghỉ của phụ huynh, nhắc nghỉ mắt; 21 kiểm thử mới; cập nhật báo cáo, README, PRIVACY, THREATMODEL | 211/211 kiểm thử trên Linux; Claude chạy lại qua SSH trên máy ảo Windows 11: 205 đạt, 6 bỏ qua, và thử thật ba chức năng mới | *(nhóm điền)* |
| 28/12/2026 | Google Antigravity | Tạo graph để hiểu bản chất đồ án | Đồ thị mã nguồn (tạo bằng Graphify), dùng để nhóm tìm hiểu | *(nhóm điền)* | *(nhóm điền)* |
| 28/12/2026 | Claude | Biên tập video demo và lồng tiếng | Video demo đã biên tập, có lồng tiếng | *(nhóm điền)* | *(nhóm điền)* |

## AI làm sai và cách phát hiện

- Lệnh cài Windows Service do AI viết trước đây không chạy được: `python -m agent.service --startup auto install` báo `unrecognized arguments`. Kiểm thử cũ chỉ đọc văn bản mã nguồn nên không phát hiện. Đã tách thành `agent/win_service.py`.
- *(nhóm bổ sung lỗi gặp khi thử trên Windows)*
