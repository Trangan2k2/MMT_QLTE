# Khai báo sử dụng công cụ AI (AI_USAGE.md)

| Thành phần                  | Công cụ sử dụng     | Mục đích                                                                                                           | Cách kiểm chứng                                                            |
| --------------------------- | ------------------- | ------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------- |
| Server & Dashboard (`app/`) | Trợ lý lập trình AI | Khung FastAPI, SQLAlchemy, giao diện Jinja2, kiểm tra bảo mật                                                      | Chạy kiểm thử tự động `pytest` và kiểm thử thủ công trên trình duyệt       |
| Windows Agent (`agent/`)    | Trợ lý lập trình AI | DNS Proxy UDP (`127.0.0.1:53`), App Controller (`psutil` + SHA-256), ScreenTime (`monotonic`), LocalStore, Tray UI | Unit test & Integration test (`tests/test_agent.py`, `tests/test_flow.py`) |
| Tài liệu (`docs/`)          | Trợ lý lập trình AI | Soạn khung `PRIVACY.md`, `THREATMODEL.md`                                                                          | Nhóm tự rà soát đối chiếu với mã nguồn thực tế                             |
