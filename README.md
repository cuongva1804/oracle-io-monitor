# Oracle I/O Monitor

Công cụ giám sát I/O Oracle: sơ đồ dòng chảy thời gian thực, phát hiện nghẽn,
replay lịch sử, chẩn đoán dự báo, SQL rewrite & index analyzer.

## Cấu trúc

- `frontend/` — dashboard HTML (hiện đang dùng dữ liệu mô phỏng, xem ghi chú trong file).
- `backend/` — collector + API FastAPI kết nối Oracle thật. Xem `backend/README.md` để chạy.
- `docs/oracle_queries.sql` — toàn bộ câu SQL nguồn (v$ views) dùng trong backend, có ghi chú
  chỗ nào cần license Diagnostics/Tuning Pack và cách thay thế khi không có.

## Trạng thái hiện tại

- [x] Thiết kế kiến trúc (xem diagram trong lịch sử trao đổi / backend/README.md)
- [x] Khung collector + API FastAPI
- [x] Dashboard demo (dữ liệu mock)
- [ ] Nối frontend với backend thật (thay `fetch`/`WebSocket` cho các hàm mock trong `frontend/oracle_io_monitor.html`)
- [ ] Thuật toán dự báo thật (hiện mới có chỗ lưu dữ liệu)
- [ ] Job dọn dữ liệu cũ theo retention
- [ ] Xác thực cho API trước khi mở ra ngoài mạng nội bộ rộng hơn

## Bảo mật

- Không commit file `.env` chứa mật khẩu Oracle/Postgres (`.gitignore` đã loại trừ).
- User Oracle dùng cho collector (`monitor_ro`) chỉ có quyền đọc + quyền tạo/xoá
  index thử nghiệm ở mức hạn chế — xem phần GRANT cuối `docs/oracle_queries.sql`.
