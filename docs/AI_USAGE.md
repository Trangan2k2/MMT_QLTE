# Khai báo sử dụng công cụ AI (AI_USAGE.md)

## Mức độ sử dụng AI

Nhóm dùng AI cho toàn bộ dự án, gồm viết mã, viết kiểm thử tự động, soạn tài liệu và biên tập video demo. Vai trò của nhóm là quyết định cấu trúc và kiểm thử sản phẩm. Khung thư mục ban đầu do Google Antigravity tạo.

## Các phần đã dùng AI

| Thành phần                  | Công cụ sử dụng     | Mục đích                                                                                                           | Cách kiểm chứng                                                            |
| --------------------------- | ------------------- | ------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------- |
| Khung dự án ban đầu | Google Antigravity | Tạo khung phát triển ứng dụng và cấu trúc thư mục | *(nhóm điền)* |
| Server & Dashboard (`app/`) | Google Antigravity (10–25/12), Claude (từ 26/12) | Khung FastAPI, SQLAlchemy, giao diện Jinja2, kiểm tra bảo mật                                                      | Chạy kiểm thử tự động `pytest` và kiểm thử thủ công trên trình duyệt       |
| Windows Agent (`agent/`)    | Google Antigravity (10–25/12), Claude (từ 26/12) | DNS Proxy UDP (`127.0.0.1:53`), App Controller (`psutil` + SHA-256), ScreenTime (`monotonic`), LocalStore, Tray UI | Unit test & Integration test (`tests/test_agent.py`, `tests/test_flow.py`) |
| Tài liệu (`docs/`, README) | Google Antigravity (10–25/12), Claude (từ 26/12) | Antigravity: bản đầu của README, PRIVACY, THREATMODEL và tài liệu kiến trúc. Claude: viết nháp và hoàn thiện báo cáo, cập nhật các tài liệu trên, soạn kịch bản kiểm thử và kịch bản video | Nhóm tự rà soát đối chiếu với mã nguồn thực tế |
| Tìm hiểu đồ án | Google Antigravity | Tạo đồ thị (graph) để nhóm hiểu bản chất đồ án | *(nhóm điền)* |
| Video demo | Claude; edge-tts (giọng đọc AI của Microsoft) | Claude biên tập video và viết script lồng tiếng; edge-tts tạo giọng đọc | *(nhóm điền)* |

## Nhật ký theo từng lần dùng

Các lần dùng AI trước 26/12/2026 do nhóm kê khai lại, đối chiếu với lịch sử commit.

| Ngày | Công cụ | Yêu cầu | Kết quả AI trả về | Cách kiểm chứng | Nhóm đã xem lại |
|---|---|---|---|---|---|
| 10/12/2026 | Google Antigravity | Tạo khung phát triển ứng dụng và cấu trúc thư mục | Khung ứng dụng và cấu trúc thư mục ban đầu | Khởi tạo repo GitHub và đẩy thư mục lên lần đầu tiên | *(nhóm điền)* |
| 10–25/12/2026 | Google Antigravity | Viết mã server và agent, soạn tài liệu ban đầu | Mã trong app/, agent/, scripts/; kiểm thử tự động; README, ARCHITECTURE, AGENT_ARCHITECTURE, PRIVACY, THREATMODEL bản đầu | Tạo requirement từ tài liệu thầy giao và các luật lệ đối với Agent trong quá trình code. Tạo ra 1 phiên bản tối giản để hiểu được bản chất | *(nhóm điền)* |
| 26/12/2026 | Claude (Opus 5.6) | Đối chiếu đồ án với đề, lập kế hoạch 2 ngày | Danh sách chỗ lệch đề, kế hoạch | Chạy 86 kiểm thử có sẵn, tái hiện lỗi tua đồng hồ bằng script | *(nhóm điền)* |
| 26/12/2026 | Claude (Opus 5.6) | Sửa các chỗ lệch đề | Mã nguồn: đồng hồ tin cậy, biểu tượng khay, `win_service.py`, ghim CA, AES-GCM, ACL, vai trò admin, `bench.py`; 21 kiểm thử mới | 107/107 kiểm thử trên Linux; chạy thật server HTTPS và agent trên Linux. **Chưa kiểm chứng trên Windows** | *(nhóm điền)* |
| 26/12/2026 | Claude (Opus 5.6) | Viết nháp báo cáo Word | Bản nháp báo cáo, sơ đồ, ảnh chụp giao diện | Đối chiếu với mã nguồn | *(nhóm điền)* |
| 26/12/2026 | Claude (Opus 5.6) | Soạn kịch bản kiểm thử chức năng | Kịch bản kiểm thử; phát hiện và sửa 2 lỗi: agent không khởi động được sau khi gộp nhánh, cửa sổ nhắc giờ giữ chân màn hình khóa | Tái hiện từng lỗi trước khi sửa, 123/123 kiểm thử trên Linux | *(nhóm điền)* |
| 27/12/2026 | Claude (Opus 5.6) | Sửa lỗi nhóm gặp khi thử trên Windows | Các bản sửa cho các lỗi gặp trên Windows và script chạy agent bằng một lệnh | Nhóm thử lại trên Windows trước khi gộp mã; 190/190 kiểm thử trên Linux | *(nhóm điền)* |
| 27/12/2026 | Claude (Opus 5.6) | Chạy các ca F1–F4, F6, F10–F12, đo hiệu năng phần G trên máy ảo | Số liệu, ảnh chụp màn hình; phân tích F5, F7, F8, F9 (không chạy thật) | Số liệu thô lưu trong `docs/BaoCao`; nhóm tự đo độ trễ chính sách | *(nhóm điền)* |
| 27/12/2026 | Claude (Opus 5.6) | Hoàn thiện và tách báo cáo từ bản nháp; soạn kịch bản quay video | Điền kết quả, ảnh, bảng tổng hợp và nhận xét | Tạo kịch bản dựa trên các tính năng tiêu biểu mà phụ huynh và trẻ sẽ thật sự dùng nhiều | *(nhóm điền)* |
| 28/12/2026 | Claude (Opus 5.6) | Chấm thử đồ án theo đề, sửa ba lỗi, thêm ba chức năng, hoàn thiện hồ sơ | Sửa giờ của sự kiện, kiểm tra chữ ký luật đã lưu và việc mở trùng giao diện; thêm gỡ cài đặt bằng mật khẩu, tạm nghỉ của phụ huynh, nhắc nghỉ mắt; 21 kiểm thử mới; cập nhật báo cáo, README, PRIVACY, THREATMODEL | 211/211 kiểm thử trên Linux; Claude chạy lại qua SSH trên máy ảo Windows 11: 205 đạt, 6 bỏ qua, và thử thật ba chức năng mới | *(nhóm điền)* |
| 28/12/2026 | Claude (Opus 5.6) | Soạn kịch bản video 5–7 phút; đo lại độ trễ chính sách qua HTTPS | Kịch bản chia lời cho từng người; số liệu đo trên Windows | Số liệu thô: policy.csv và policy_https.csv trong docs/BaoCao/so_lieu | *(nhóm điền)* |
| 28/12/2026 | Google Antigravity | Tạo graph để hiểu bản chất đồ án | Đồ thị mã nguồn (tạo bằng Graphify), dùng để nhóm tìm hiểu | Sử dụng graphify để hiểu được mối liên hệ giữa các hàm và tham số | *(nhóm điền)* |
| 28/12/2026 | Claude; edge-tts (giọng đọc AI) | Biên tập video demo và lồng tiếng | Video demo đã biên tập, có chữ trên hình và giọng đọc AI tiếng Việt | Dùng giọng lồng tiếng miễn phí và Claude để ghép thành video hoàn chỉnh | *(nhóm điền)* |
| 28/12/2026 | Claude (Opus 5.6) | Soạn phần khai báo sử dụng AI | Nội dung AI_USAGE.md và nhật ký này | Dựa trên lịch sử commit của GitHub và các session làm việc với Agent trên Visual Studio Code | *(nhóm điền)* |
| 28/12/2026 | Claude (Opus 5.6) | Chạy bổ sung trên máy ảo Windows 11 và gộp hai báo cáo thành một tệp | Ảnh HTTPS và ghim CA, gói tin TLS, pytest 211 ca, thử Safe Mode và tài khoản Windows khác; tệp BaoCao_DayDu | Ảnh H_*.png, F7, F9 trong docs/BaoCao; https_tls.pcapng trong docs/BaoCao/so_lieu | *(nhóm điền)* |
| 29/12/2026 | Claude (Opus 5.6) | Hoàn thiện bốn mục bắt buộc còn một phần | Chế độ chỉ cho phép ứng dụng trong danh sách, hình minh họa cho trẻ, giá trị cũ và mới trong nhật ký, token 15 phút cho trang `/kid`; 16 kiểm thử mới; cập nhật ba báo cáo và tài liệu | 227/227 kiểm thử trên Linux; trên máy ảo Windows 11: 221 đạt, 6 bỏ qua; thử đóng ứng dụng thật, ảnh `I_*.png` trong docs/BaoCao | *(nhóm điền)* |

## AI làm sai và cách phát hiện

- Lệnh cài Windows Service do AI viết trước đây không chạy được: `python -m agent.service --startup auto install` báo `unrecognized arguments`. Kiểm thử cũ chỉ đọc văn bản mã nguồn nên không phát hiện. Đã tách thành `agent/win_service.py`.
- Agent bị đóng đột ngột thì DNS của máy không được trả lại như cũ (ca A3 trên Windows). Đã thêm tiến trình canh để trả lại DNS.
- Khi dùng thử, nhóm phát hiện thêm các lỗi mà kiểm thử tự động lúc đó không lộ ra: dashboard không báo ghép đôi thành công; màn hình khóa che nút ghép đôi lại; thông báo khó đọc ở giao diện tối; máy bị phụ huynh khóa lại gửi yêu cầu thêm giờ thay vì xin mở khóa. Các lỗi này đã được sửa.
- Dùng máy liên tục 20 phút mà không hiện lời nhắc nhìn xa 6 m. Nguyên nhân: giao diện của trẻ im lặng một lúc thì agent coi như trẻ đã nghỉ và đếm lại từ đầu. Đã sửa: mất tín hiệu ngắn chỉ tạm ngưng bộ đếm; chỉ đếm lại khi trẻ nghỉ quá 5 phút, máy khóa hoặc mất tín hiệu quá 5 phút.
- Trang web đang mở (ví dụ zalo.me) vẫn dùng được sau khi phụ huynh chặn, dù thông báo đã chặn hiện liên tục. Nguyên nhân: Windows còn giữ địa chỉ IP cũ trong bộ nhớ đệm DNS. Đã sửa ba chỗ: tên miền bị chặn thủ công được gỡ khỏi danh sách ngoại lệ; agent xóa bộ nhớ đệm DNS ngay khi nhận luật mới; TTL của phản hồi DNS còn tối đa 30 giây. Giới hạn còn lại: kết nối đã mở từ trước không bị ngắt, nên trang có thể chạy tiếp cho tới khi đóng tab hoặc trình duyệt.
