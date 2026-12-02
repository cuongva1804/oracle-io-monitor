# Yêu cầu kỹ thuật (trích từ tài liệu spec/đấu thầu)

Nguồn: ảnh chụp bảng yêu cầu kỹ thuật (trang 12-13 và trang 8 của tài liệu gốc). Đã có đủ
mục 1-6.

| STT | Nội dung | Yêu cầu kỹ thuật |
|---|---|---|
| 1 | Giám sát, chẩn đoán hiệu năng trực quan theo thời gian thực | - Hiển thị luồng vào/ra dữ liệu (Visual I/O flow) dạng sơ đồ/biểu đồ động theo thời gian thực; tự động phát hiện điểm nghẽn (bottleneck) về hiệu năng.<br>- Cho phép phát lại (replay/playback) hoạt động lịch sử để truy tìm nguyên nhân các sự cố đã xảy ra trong quá khứ; hỗ trợ chẩn đoán dự báo (predictive diagnostics) nhằm phòng ngừa sự cố — tích hợp ngay trong phần mềm. |
| 2 | Tối ưu hóa truy vấn SQL chuyên sâu | - Có module tự động sinh nhiều câu lệnh SQL tương đương (SQL Rewrite) và so sánh chi phí (Cost) cùng thời gian thực thi (Elapsed time) giữa các phương án; đề xuất phương án tối ưu nhất mà không làm thay đổi logic ứng dụng, thao tác ngay trong trình soạn thảo SQL.<br>- Hỗ trợ phân tích và mô phỏng tác động của chỉ mục (Index Analyzer) dựa trên khối lượng công việc thực tế; dò tìm, bắt câu lệnh SQL theo thời gian thực từ các ứng dụng client. |
| 3 | Quản trị đối tượng và tự động hóa | - Quản lý toàn diện các đối tượng CSDL: Table, Index, View, Stored Procedure, Function, Trigger, Sequence…<br>- Cung cấp công cụ thiết kế tự động hóa tác vụ (Automation Designer) hỗ trợ thao tác kéo–thả, lập lịch và thực thi trên một hoặc nhiều CSDL cùng lúc. |
| 4 | So sánh và đồng bộ Schema/Dữ liệu | - So sánh và đồng bộ cấu trúc (Schema) và dữ liệu giữa hai hoặc nhiều CSDL khác nhau; tự động sinh script đồng bộ.<br>- Hỗ trợ so sánh cấu trúc với một baseline cố định bằng tệp ảnh chụp (snapshot) offline của chính phần mềm. |
| 5 | Kiểm tra sức khỏe và quản lý dung lượng | - Thực hiện tối thiểu 200 hạng mục kiểm tra sức khỏe CSDL (Health Check) về hiệu năng, cấu hình và bảo mật, bao gồm cả môi trường ảo hóa.<br>- Quản lý không gian lưu trữ chuyên sâu; phân tích và dự báo xu hướng tăng trưởng dung lượng dựa trên dữ liệu lịch sử để chủ động mở rộng/tối ưu. |
| 6 | Quản lý phiên và môi trường đa máy chủ | - Giám sát chi tiết các phiên làm việc (Session Browser); phát hiện và ngắt phiên gây treo/khóa hệ thống ngay trên giao diện quản trị.<br>- Quản lý người dùng và phân quyền truy cập tập trung cho nhiều CSDL/máy chủ trong cùng một giao diện. |

## Đối chiếu với phạm vi hiện tại của project

Project `oracle-io-monitor` hiện tại (xem `frontend/`, `backend/`) được xây dựng **bám sát
đúng mục 1 và 2** của bảng này (dashboard I/O flow + bottleneck + replay + predictive ở
mục 1; SQL Rewrite + Index Analyzer ở mục 2). Các mục 3-6 là phạm vi rộng hơn, **chưa được
triển khai**:

| Mục trong spec | Có trong project hiện tại? | Ghi chú |
|---|---|---|
| 1 — Visual I/O flow + bottleneck + replay + predictive | ⚠️ Khung sườn | `frontend/oracle_io_monitor.html` đã có đủ 4 tính năng nhưng đang chạy **dữ liệu mock**; `backend/` đã có collector/API để nối dữ liệu thật nhưng predictive mới là moving-average đơn giản, chưa phải mô hình dự báo đầy đủ |
| 2 — SQL Rewrite + Index Analyzer | ⚠️ Khung sườn | `backend/db_oracle.py::explain_cost()` đã dùng được `EXPLAIN PLAN` thật; phần sinh biến thể SQL vẫn cần tự liệt kê (chưa có DBMS_SQLTUNE do license); Index Analyzer mới có kỹ thuật invisible index what-if, chưa tích hợp bắt SQL real-time vào UI |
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
