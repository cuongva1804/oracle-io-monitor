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

Trong artifact demo, thay các hàm `tickLive()`, `renderWaits()`, `drawTrend()`
bằng `fetch('/metrics/live')` hoặc mở `WebSocket('ws://<host>:8080/ws/live')`
và cập nhật DOM từ dữ liệu trả về thay vì `rand()`.

## Việc còn thiếu (chưa làm trong khung sườn này)

- Predictive diagnostics: mới có chỗ lưu dữ liệu, chưa viết thuật toán
  dự báo (gợi ý: moving average + z-score trên bảng `monitor.metrics`).
- Index Analyzer "what-if": khung `explain_cost()` đã có, cần thêm hàm
  tạo/xóa invisible index theo đúng mẫu trong `oracle_queries.sql` mục 7.
- Dọn dữ liệu cũ theo `RETENTION_DAYS`: cần thêm 1 job định kỳ (cron/pg_cron)
  chạy câu DELETE ghi sẵn trong `schema.sql`.
- Xác thực cho API (hiện chưa có auth) — nên thêm trước khi public ra ngoài
  mạng nội bộ rộng hơn.
