# Oracle I/O Monitor — Backend

Khung sườn backend thay thế dữ liệu mock trong artifact demo bằng dữ liệu thật từ Oracle.

## 1. Chuẩn bị Oracle

Chạy phần GRANT ở cuối file `../oracle_queries.sql` (bằng DBA) để tạo user `monitor_ro`.

## 2. Chuẩn bị Postgres

```bash
psql -h <host> -U <user> -d bvcmp_uat -f schema.sql
```

## 3. Cấu hình

Tạo file `.env` cạnh các file Python:

```
ORACLE_MONITOR_USER=monitor_ro
ORACLE_MONITOR_PASSWORD=<password>
ORACLE_MONITOR_DSN=10.29.8.65:1521/cdbims
MONITOR_PG_DSN=postgresql://user:pass@host:5432/bvcmp_uat
POLL_INTERVAL_SECONDS=15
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
4. Tab "Thời gian thực" sẽ tự poll `/metrics/live` mỗi 5 giây; tab "Replay lịch sử" gọi
   `/replay`; tab "SQL Rewrite" gọi `/analyze/rewrite` (EXPLAIN PLAN thật); tab
   "Index Analyzer" gọi `/sql/top-active` và `/analyze/index-whatif` (tạo/xoá invisible
   index thật để đo what-if — xem lưu ý bảo mật bên dưới).

CORS đã được bật ở `main.py` (`allow_origins=["*"]`) để file tĩnh gọi được từ origin khác;
**thu hẹp lại domain cụ thể trước khi đưa lên production.**

## Việc còn thiếu (chưa làm trong khung sườn này)

- Predictive diagnostics: mới có chỗ lưu dữ liệu, chưa viết thuật toán
  dự báo (gợi ý: moving average + z-score trên bảng `monitor.metrics`).
- Index Analyzer "what-if": khung `explain_cost()` đã có, cần thêm hàm
  tạo/xóa invisible index theo đúng mẫu trong `oracle_queries.sql` mục 7.
- Dọn dữ liệu cũ theo `RETENTION_DAYS`: cần thêm 1 job định kỳ (cron/pg_cron)
  chạy câu DELETE ghi sẵn trong `schema.sql`.
- Xác thực cho API (hiện chưa có auth) — nên thêm trước khi public ra ngoài
  mạng nội bộ rộng hơn.
- `/analyze/index-whatif` tạo/xoá index thật (dù là invisible) trên schema đích —
  user chạy backend cần quyền `CREATE INDEX`/`DROP INDEX`, cân nhắc kỹ trước khi
  bật tính năng này trên production; nên giới hạn ở UAT/test trước.
- CORS hiện mở `allow_origins=["*"]` để tiện test — thu hẹp lại trước khi deploy thật.
