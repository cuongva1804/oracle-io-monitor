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
# Tuỳ chọn — mặc định là monitor.db trong thư mục chạy:
MONITOR_SQLITE_PATH=monitor.db
```

## 4. Cài đặt & chạy

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8080
```

## 5. Kiểm tra

```bash
curl http://localhost:8080/metrics/live
curl http://localhost:8080/flow
curl "http://localhost:8080/replay?metric=active_sessions&hours=24"
```

## 6. Kết nối frontend

`frontend/oracle_io_monitor.html` ĐÃ được nối vào backend thật (không còn `Math.random()`
cho dữ liệu). Cách dùng:

1. Chạy backend theo bước 4.
2. Mở file `frontend/oracle_io_monitor.html` bằng trình duyệt (double-click hoặc
   `python3 -m http.server` rồi mở qua `http://localhost:8000/oracle_io_monitor.html`).
3. Nếu backend không chạy cùng origin với file HTML, nhập địa chỉ vào ô **API base**
   ở góc trên bên phải, ví dụ `http://localhost:8080`, hoặc thêm `?api=http://localhost:8080`
   vào URL khi mở file.
4. Tab "Thời gian thực" sẽ tự poll `/metrics/live` mỗi 5 giây (KPI + bottleneck) và
   `/flow` mỗi 5 giây (sơ đồ dòng chảy I/O — số hạt, tốc độ, nhãn số phiên dưới mỗi
   node đều lấy từ `v$session` thật, map theo `wait_class`: `User I/O`→Datafiles,
   `Commit`→LGWR, `System I/O`→Archive dest, `Idle`→Listener, còn lại (CPU/Concurrency/
   Network/...)→Instance); tab "Replay lịch sử" gọi `/replay`; tab "SQL Rewrite" gọi
   `/analyze/rewrite` (EXPLAIN PLAN thật); tab "Index Analyzer" gọi `/sql/top-active`
   và `/analyze/index-whatif` (tạo/xoá invisible index thật để đo what-if — xem lưu ý
   bảo mật bên dưới).

CORS đã được bật ở `main.py` (`allow_origins=["*"]`) để file tĩnh gọi được từ origin khác;
**thu hẹp lại domain cụ thể trước khi đưa lên production.**

## Việc còn thiếu (chưa làm trong khung sườn này)

- Predictive diagnostics: mới có chỗ lưu dữ liệu, chưa viết thuật toán
  dự báo (gợi ý: moving average + z-score trên bảng `monitor.metrics`).
- Index Analyzer "what-if": khung `explain_cost()` đã có, cần thêm hàm
  tạo/xóa invisible index theo đúng mẫu trong `oracle_queries.sql` mục 7.
- Dọn dữ liệu cũ theo `RETENTION_DAYS`: cần thêm 1 job định kỳ chạy
  `DELETE FROM metrics WHERE ts < ?` (SQLite không có pg_cron, dùng APScheduler
  có sẵn trong project để tự lập lịch job này).
- SQLite là lựa chọn tạm thời — xem mục 2 ở trên về giới hạn và cách quay lại Postgres sau này.
- Xác thực cho API (hiện chưa có auth) — nên thêm trước khi public ra ngoài
  mạng nội bộ rộng hơn.
- `/analyze/index-whatif` tạo/xoá index thật (dù là invisible) trên schema đích —
  user chạy backend cần quyền `CREATE INDEX`/`DROP INDEX`, cân nhắc kỹ trước khi
  bật tính năng này trên production; nên giới hạn ở UAT/test trước.
- CORS hiện mở `allow_origins=["*"]` để tiện test — thu hẹp lại trước khi deploy thật.
