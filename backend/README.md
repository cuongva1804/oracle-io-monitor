# Oracle I/O Monitor — Backend

Khung sườn backend thay thế dữ liệu mock trong artifact demo bằng dữ liệu thật từ Oracle.

## 1. Chuẩn bị Oracle

Chạy phần GRANT ở cuối file `../oracle_queries.sql` (bằng DBA) để tạo user `monitor_ro`.

## 2. Lưu trữ: SQLite (tạm thay Postgres)

Không cần cài đặt hay chuẩn bị gì — file `monitor.db` (SQLite) tự được tạo cùng toàn bộ
bảng cần thiết ngay lần đầu `uvicorn main:app` chạy (`ts.init_db()` trong `main.py`).

> Giới hạn cần biết: SQLite phù hợp cho 1 instance giám sát, ít người dùng đồng thời.
> Nếu sau này cần nhiều người cùng ghi/đọc liên tục hoặc tách server lưu trữ riêng,
> nên quay lại Postgres — chỉ cần viết lại `db_store.py` giữ nguyên tên hàm, các module
> khác (`collector.py`, `connections.py`, `automation_designer.py`, `schema_compare.py`,
> `session_manager.py`, `main.py`) không cần đổi.

## 3. Cấu hình

Tạo file `.env` cạnh các file Python:

```
ORACLE_MONITOR_USER=monitor_ro
ORACLE_MONITOR_PASSWORD=<password>
ORACLE_MONITOR_DSN=10.29.8.65:1521/cdbims
POLL_INTERVAL_SECONDS=15
# Tuỳ chọn — đặt =1 nếu kết nối bị cắt ngay với lỗi DPY-4011 (ví dụ Oracle chạy trong VM
# QEMU dùng user-mode networking, không hỗ trợ gói out-of-band):
ORACLE_DISABLE_OOB=0
# Tuỳ chọn — mặc định là monitor.db trong thư mục chạy:
MONITOR_SQLITE_PATH=monitor.db
# Tuỳ chọn — tên kết nối đại diện cho CSDL chính trong RBAC (mặc định "primary"):
PRIMARY_CONNECTION_NAME=primary
# Tuỳ chọn — origin được phép gọi API từ trình duyệt, phân tách bằng dấu phẩy (mặc định "*"):
CORS_ORIGINS=http://monitor.noibo.local:8000
```

## 4. Cài đặt & chạy

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8080
```

## 5. Xác thực & phân quyền

Mọi endpoint đều yêu cầu header `Authorization: Bearer <token>`, trừ `/docs` và
`/openapi.json`. Riêng WebSocket `/ws/live` truyền token qua `?token=<token>`.
Sai hoặc thiếu token thì API trả về **401**. Token đúng nhưng thiếu quyền thì trả về **403**.

**Khởi tạo admin đầu tiên** (chạy trong thư mục `backend/`, cạnh file `.env`):

```bash
python manage_auth.py create-user admin --display-name "Quản trị viên"
python manage_auth.py grant admin primary admin
python manage_auth.py issue-token admin --label "laptop" --expires-days 90
# -> in ra token dạng oim_..., chỉ hiển thị 1 lần, lưu lại ngay
```

Các lệnh khác: `list-tokens [user]`, `revoke-token <id>`, `list-permissions <user>`.
Kết nối `primary` (CSDL chính trong `ORACLE_MONITOR_*`) được tự đăng ký khi chạy backend
hoặc CLI. Kết nối khác đăng ký qua `POST /connections` rồi cấp quyền riêng: admin trên
`primary` **không** tự động có quyền trên các kết nối khác.

**Role tối thiểu cho từng endpoint** (viewer < operator < admin):

| Role | Endpoint | Kiểm tra trên |
|---|---|---|
| viewer | `/metrics/live`, `/flow`, `/replay`, `/analyze/rewrite`, `/sql/top-active`, `/objects*` (GET), `/sessions`, `/sessions/blocking-tree`, `/healthcheck/run`, `/capacity/forecast`, `/connections` (GET), `/automation/jobs` (GET), `.../history`, `/ws/live` | `primary` |
| viewer | `/compare/schema`, `/compare/data`, `/compare/with-snapshot` | từng target |
| operator | `/sessions/kill`, `/sessions/kill-audit` | `primary` |
| operator | `/compare/snapshot`, `POST /automation/jobs/{id}/run` | từng target |
| admin | `/objects/drop`, `/analyze/index-whatif`, `POST /connections`, `/rbac/grant` | `primary` |
| admin | `POST /automation/jobs` (job chứa SQL tuỳ ý) | từng target |
| (đã đăng nhập) | `/auth/me`; `/rbac/permissions?username=` của chính mình (xem của người khác cần admin) | — |

`/sessions/kill` ghi `actor` vào audit **lấy từ user của token**, không nhận từ body
request nữa, để không giả mạo được người thực hiện.

## 6. Kiểm tra

```bash
TOKEN=oim_...   # token vừa phát ở mục 5
curl -H "Authorization: Bearer $TOKEN" http://localhost:8080/auth/me
curl -H "Authorization: Bearer $TOKEN" http://localhost:8080/metrics/live
curl -H "Authorization: Bearer $TOKEN" http://localhost:8080/flow
curl -H "Authorization: Bearer $TOKEN" "http://localhost:8080/replay?metric=active_sessions&hours=24"
```

## 7. Kết nối frontend

`frontend/oracle_io_monitor.html` ĐÃ được nối vào backend thật (không còn `Math.random()`
cho dữ liệu). Cách dùng:

1. Chạy backend theo bước 4.
2. Mở file `frontend/oracle_io_monitor.html` bằng trình duyệt (double-click hoặc
   `python3 -m http.server` rồi mở qua `http://localhost:8000/oracle_io_monitor.html`).
3. Nếu backend không chạy cùng origin với file HTML, nhập địa chỉ vào ô **API base**
   ở góc trên bên phải, ví dụ `http://localhost:8080`, hoặc thêm `?api=http://localhost:8080`
   vào URL khi mở file.
4. Dán API token (mục 5) vào ô **API token**. Token được giữ trong `sessionStorage` và mất
   khi đóng tab. Không truyền token qua URL. Tab Index Analyzer gọi `/analyze/index-whatif`,
   nên cần token của user có quyền admin. Các tab còn lại chỉ cần quyền viewer.
5. Tab "Thời gian thực" sẽ tự poll `/metrics/live` mỗi 5 giây (KPI + bottleneck) và
   `/flow` mỗi 5 giây (sơ đồ dòng chảy I/O — số hạt, tốc độ, nhãn số phiên dưới mỗi
   node đều lấy từ `v$session` thật, map theo `wait_class`: `User I/O`→Datafiles,
   `Commit`→LGWR, `System I/O`→Archive dest, `Idle`→Listener, còn lại (CPU/Concurrency/
   Network/...)→Instance); tab "Replay lịch sử" gọi `/replay`; tab "SQL Rewrite" gọi
   `/analyze/rewrite` (EXPLAIN PLAN thật); tab "Index Analyzer" gọi `/sql/top-active`
   và `/analyze/index-whatif` (tạo/xoá invisible index thật để đo what-if — xem lưu ý
   bảo mật bên dưới).

**Đơn vị số liệu I/O:** `iops_read`/`iops_write` là số request mỗi giây, còn
`io_read_mb_s`/`io_write_mb_s` là MB mỗi giây. Collector lấy hiệu giữa 2 lần poll
`v$iostat_file` (vốn là bộ đếm tích luỹ) rồi chia cho thời gian giữa 2 lần poll. Vì vậy
sau khi khởi động backend phải chờ khoảng 2 chu kỳ poll mới có giá trị đầu tiên.

CORS cấu hình bằng `CORS_ORIGINS` trong `.env` (mặc định `*` để file tĩnh gọi được từ
origin khác); **đặt domain cụ thể trước khi đưa lên production.**

## Việc còn thiếu (chưa làm trong khung sườn này)

- Predictive diagnostics: mới có chỗ lưu dữ liệu, chưa viết thuật toán
  dự báo (gợi ý: moving average + z-score trên bảng `monitor.metrics`).
- Index Analyzer "what-if": khung `explain_cost()` đã có, cần thêm hàm
  tạo/xóa invisible index theo đúng mẫu trong `oracle_queries.sql` mục 7.
- Dọn dữ liệu cũ theo `RETENTION_DAYS`: cần thêm 1 job định kỳ chạy
  `DELETE FROM metrics WHERE ts < ?` (SQLite không có pg_cron, dùng APScheduler
  có sẵn trong project để tự lập lịch job này).
- SQLite là lựa chọn tạm thời — xem mục 2 ở trên về giới hạn và cách quay lại Postgres sau này.
- Xác thực đã có (mục 5) nhưng backend chưa tự phục vụ HTTPS. Khi truy cập ngoài máy chủ,
  cần đặt reverse proxy có TLS phía trước, nếu không token sẽ đi qua mạng dưới dạng rõ.
- Chưa có giới hạn số lần thử token (rate limit). Token dài 256 bit nên không đoán được,
  nhưng vẫn nên thêm rate limit ở reverse proxy.
- `/analyze/index-whatif` tạo/xoá index thật (dù là invisible) trên schema đích —
  user chạy backend cần quyền `CREATE INDEX`/`DROP INDEX`, cân nhắc kỹ trước khi
  bật tính năng này trên production; nên giới hạn ở UAT/test trước.
- CORS mặc định `*` để tiện test — đặt `CORS_ORIGINS` về domain thật trước khi deploy.
