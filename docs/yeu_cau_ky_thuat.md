# Yêu cầu kỹ thuật (trích từ tài liệu spec/đấu thầu)

Nguồn: ảnh chụp bảng yêu cầu kỹ thuật (trang 7-9 của tài liệu gốc). Mục 1-2 chưa có ảnh,
cần bổ sung khi có.

| STT | Nội dung | Yêu cầu kỹ thuật |
|---|---|---|
| 1 | *(chưa có ảnh)* | *(chưa có ảnh)* |
| 2 | *(chưa có ảnh)* | *(chưa có ảnh)* |
| 3 | Quản trị đối tượng và tự động hóa | - Quản lý toàn diện các đối tượng CSDL: Table, Index, View, Stored Procedure, Function, Trigger, Sequence…<br>- Cung cấp công cụ thiết kế tự động hóa tác vụ (Automation Designer) hỗ trợ thao tác kéo–thả, lập lịch và thực thi trên một hoặc nhiều CSDL cùng lúc. |
| 4 | So sánh và đồng bộ Schema/Dữ liệu | - So sánh và đồng bộ cấu trúc (Schema) và dữ liệu giữa hai hoặc nhiều CSDL khác nhau; tự động sinh script đồng bộ.<br>- Hỗ trợ so sánh cấu trúc với một baseline cố định bằng tệp ảnh chụp (snapshot) offline của chính phần mềm. |
| 5 | Kiểm tra sức khỏe và quản lý dung lượng | - Thực hiện tối thiểu 200 hạng mục kiểm tra sức khỏe CSDL (Health Check) về hiệu năng, cấu hình và bảo mật, bao gồm cả môi trường ảo hóa.<br>- Quản lý không gian lưu trữ chuyên sâu; phân tích và dự báo xu hướng tăng trưởng dung lượng dựa trên dữ liệu lịch sử để chủ động mở rộng/tối ưu. |
| 6 | Quản lý phiên và môi trường đa máy chủ | - Giám sát chi tiết các phiên làm việc (Session Browser); phát hiện và ngắt phiên gây treo/khóa hệ thống ngay trên giao diện quản trị.<br>- Quản lý người dùng và phân quyền truy cập tập trung cho nhiều CSDL/máy chủ trong cùng một giao diện. |

## Đối chiếu với phạm vi hiện tại của project

Project `oracle-io-monitor` hiện tại (xem `frontend/`, `backend/`) mới triển khai phần
**giám sát I/O + phát hiện nghẽn + replay + SQL rewrite/index what-if** — tương ứng gần nhất
với các mục đã thiết kế trước đó, KHÔNG phải với bảng yêu cầu này. Bảng yêu cầu này mô tả
phạm vi rộng hơn nhiều của một công cụ quản trị CSDL tổng thể:

| Mục trong spec | Có trong project hiện tại? | Ghi chú |
|---|---|---|
| 3 — Quản trị đối tượng (Table/Index/View/SP/Function/Trigger/Sequence) + Automation Designer | ❌ Chưa có | Cần module DDL management + workflow/scheduler kéo-thả riêng |
| 3 — Automation Designer đa CSDL | ❌ Chưa có | Cần kiến trúc multi-connection, job scheduler (ví dụ Airflow/APScheduler mở rộng) |
| 4 — So sánh/đồng bộ Schema & Data | ❌ Chưa có | Cần engine diff DDL + diff data + sinh script, có thể dựa `DBMS_METADATA`, `DBMS_COMPARISON` |
| 4 — So sánh với baseline snapshot offline | ❌ Chưa có | Cần định dạng snapshot riêng + engine so sánh offline |
| 5 — Health Check ≥200 hạng mục | ⚠️ Một phần | Bottleneck/wait-event hiện tại chỉ là vài chục chỉ số; cần mở rộng danh mục lớn hơn nhiều (performance, config, security, virtualization) |
| 5 — Dự báo dung lượng (capacity forecasting) | ⚠️ Một phần | Module Predictive hiện tại mới dự báo IOPS/risk score ngắn hạn, chưa có dự báo dung lượng tablespace/datafile dài hạn |
| 6 — Session Browser + ngắt phiên treo/khóa | ⚠️ Một phần | Dashboard hiện tại mới hiển thị session trong sơ đồ dòng chảy (đọc `v$session`), **chưa có nút ngắt phiên** (cần `ALTER SYSTEM KILL SESSION`) và chưa tự phát hiện phiên bị khóa (cần thêm `v$lock`/`v$session_blockers`) |
| 6 — Quản lý user & phân quyền tập trung đa CSDL/máy chủ | ❌ Chưa có | Cần thêm bảng đăng ký nhiều kết nối (multi-target), và lớp RBAC riêng của chính công cụ (không phải RBAC của Oracle) để phân quyền ai được xem/thao tác CSDL nào |

## Việc cần làm tiếp nếu muốn triển khai đủ theo spec

1. Bổ sung mục 1, 2 (chưa có trong ảnh) để có bức tranh đầy đủ yêu cầu.
2. Thiết kế thêm 2 module lớn: **Object Manager** (CRUD + script DDL cho mọi loại object)
   và **Automation Designer** (workflow kéo-thả, lập lịch, chạy trên nhiều CSDL).
3. Thiết kế module **Schema/Data Compare**: dùng `DBMS_METADATA.GET_DDL` để lấy DDL so sánh
   theo text-diff, và `DBMS_COMPARISON` (built-in Oracle) cho data compare — có license riêng
   cần kiểm tra (Change Management Pack).
4. Mở rộng Health Check: liệt kê danh mục 200 hạng mục cụ thể (thường nhóm theo
   Performance / Configuration / Security / Storage / HA / Virtualization) — cần tài liệu
   chi tiết hơn từ spec gốc để liệt kê đúng 200 mục, hiện ảnh chỉ nêu yêu cầu số lượng.
5. Thêm module dự báo dung lượng theo tablespace dựa trên lịch sử `DBA_DATA_FILES`/
   `DBA_FREE_SPACE` theo thời gian (cần tự lưu lịch sử vì Oracle không giữ sẵn, trừ khi
   có AWR).
6. Thêm module **Session Browser nâng cao**: liệt kê `v$session` kèm trạng thái
   lock/blocker (join `v$lock`, `v$session_blockers` hoặc `DBA_BLOCKERS`/`DBA_WAITERS`),
   nút ngắt phiên qua `ALTER SYSTEM KILL SESSION '<sid>,<serial#>' IMMEDIATE` (cần quyền
   `ALTER SYSTEM` — không cấp cho `monitor_ro`, phải tách user/role riêng có quyền cao hơn
   và ghi log ai bấm ngắt phiên nào).
7. Thêm lớp **quản lý nhiều CSDL/máy chủ + RBAC của riêng công cụ**: bảng đăng ký
   connection (tên, DSN, môi trường), và bảng user/role/permission độc lập với Oracle để
   quyết định ai được xem hoặc ngắt phiên trên CSDL nào — tách biệt khỏi quyền Oracle thật.
