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
- [x] Nối frontend với backend thật — `frontend/oracle_io_monitor.html` giờ gọi `/metrics/live`, `/flow`, `/replay`, `/analyze/rewrite`, `/sql/top-active`, `/analyze/index-whatif` qua `fetch()` thay vì dữ liệu ngẫu nhiên (xem `backend/README.md` mục 7)
- [x] Sơ đồ dòng chảy I/O nối `/flow` thật — số hạt/tốc độ/nhãn số phiên dưới mỗi node phản ánh đúng phân bố `wait_class` từ `v$session`, không còn animation thuần công thức toán học
- [ ] Thuật toán dự báo thật (hiện mới có chỗ lưu dữ liệu)
- [ ] Job dọn dữ liệu cũ theo retention
- [x] Xác thực cho API — Bearer token + phân quyền RBAC viewer/operator/admin theo từng kết nối (`backend/auth.py`, quản lý bằng `backend/manage_auth.py`, xem `backend/README.md` mục 5)
- [x] Mục 3 — Object Manager (`backend/object_manager.py`): liệt kê object, lấy DDL qua DBMS_METADATA, kiểm tra dependency, drop có audit
- [x] Mục 3 — Automation Designer (`backend/automation_designer.py`): định nghĩa job nhiều bước, chạy trên nhiều CSDL, lập lịch qua cron — phần kéo-thả UI chưa làm (đây là backend engine)
- [x] Mục 4 — Schema/Data Compare (`backend/schema_compare.py`): so sánh DDL live giữa 2 CSDL, sinh script đồng bộ (bản nháp), snapshot offline làm baseline, data compare bằng checksum
- [x] Mục 5 — Health Check (`backend/health_check.py`): engine mở rộng được, hiện có ~15 check mẫu (Performance/Configuration/Security/Storage) — **cần bổ sung tới 200 mục** theo cùng khuôn mẫu; đã có dự báo dung lượng tablespace bằng hồi quy tuyến tính đơn giản
- [x] Mục 6 — Session Manager + RBAC (`backend/session_manager.py`): liệt kê session kèm blocker/blocked, kill session có audit bắt buộc, RBAC riêng (viewer/operator/admin) độc lập với quyền Oracle
- [ ] Frontend UI cho mục 3-6 (hiện chỉ có API, `frontend/oracle_io_monitor.html` mới cover mục 1-2)
- [ ] Kiểm thử kỹ `object_manager.drop_object()` và `session_manager.kill_session()` trên UAT trước khi dùng thật — đây là 2 hàm có khả năng gây ảnh hưởng production nếu dùng sai
- [ ] Tách user Oracle riêng cho `session_manager.kill_session()` (cần quyền ALTER SYSTEM, không dùng chung `monitor_ro` chỉ đọc)

## Bảo mật

- Không commit file `.env` chứa mật khẩu Oracle, hay file `monitor.db` (SQLite,
  có thể chứa dữ liệu nhạy cảm như kết nối/job/audit) — cả hai đã có trong `.gitignore`.
- User Oracle dùng cho collector (`monitor_ro`) chỉ có quyền đọc + quyền tạo/xoá
  index thử nghiệm ở mức hạn chế — xem phần GRANT cuối `docs/oracle_queries.sql`.
- Mọi API đều cần token. Token chỉ lưu dạng SHA-256 trong `monitor.db`. Token là mật khẩu,
  nên chỉ gửi qua HTTPS khi đi ngoài máy chủ (đặt reverse proxy nginx/Caddy có TLS phía trước uvicorn).
