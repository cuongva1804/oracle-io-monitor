# Oracle I/O Monitor

Công cụ giám sát I/O Oracle: sơ đồ dòng chảy thời gian thực, phát hiện nghẽn,
replay lịch sử, chẩn đoán dự báo, SQL rewrite & index analyzer.

## Cấu trúc

- `frontend/` — dashboard HTML (hiện đang dùng dữ liệu mô phỏng, xem ghi chú trong file).
- `backend/` — collector + API FastAPI kết nối Oracle thật. Xem `backend/README.md` để chạy.
- `docs/oracle_queries.sql` — toàn bộ câu SQL nguồn (v$ views) dùng trong backend, có ghi chú
  chỗ nào cần license Diagnostics/Tuning Pack và cách thay thế khi không có.

## Yêu cầu kỹ thuật gốc

Xem `docs/yeu_cau_ky_thuat.md` — bảng yêu cầu trích từ tài liệu spec/đấu thầu (6 mục),
kèm đối chiếu chi tiết mục nào đã làm, mục nào chưa.

## Trạng thái hiện tại

- [x] Thiết kế kiến trúc (xem diagram trong lịch sử trao đổi / backend/README.md)
- [x] Khung collector + API FastAPI
- [x] Dashboard demo (dữ liệu mock) — khớp mục 1 (giám sát/bottleneck/replay/predictive) và mục 2 (SQL rewrite/index analyzer) của `docs/yeu_cau_ky_thuat.md`
- [ ] Nối frontend với backend thật (thay `fetch`/`WebSocket` cho các hàm mock trong `frontend/oracle_io_monitor.html`)
- [ ] Thuật toán dự báo thật (hiện mới có chỗ lưu dữ liệu)
- [ ] Job dọn dữ liệu cũ theo retention
- [ ] Xác thực cho API trước khi mở ra ngoài mạng nội bộ rộng hơn
- [ ] Mục 3-6 của spec (quản trị đối tượng, automation designer, schema/data compare, health check 200 mục, session browser nâng cao, RBAC đa CSDL) — chưa bắt đầu

## Bảo mật

- Không commit file `.env` chứa mật khẩu Oracle/Postgres (`.gitignore` đã loại trừ).
- User Oracle dùng cho collector (`monitor_ro`) chỉ có quyền đọc + quyền tạo/xoá
  index thử nghiệm ở mức hạn chế — xem phần GRANT cuối `docs/oracle_queries.sql`.
