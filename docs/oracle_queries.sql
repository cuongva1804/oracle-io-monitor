-- ============================================================
-- Oracle I/O Monitor — các câu SQL nguồn dữ liệu thật
-- User chạy các câu này: monitor_ro (chỉ SELECT, xem GRANT ở cuối file)
-- Không dùng DBA_HIST_* nếu chưa chắc có license Diagnostics Pack
-- ============================================================

-- ------------------------------------------------------------
-- 1. KPI: IOPS + Latency (panel "Thời gian thực")
-- Không cần AWR. Đọc trực tiếp từ v$iostat_file (đã là rate sẵn,
-- Oracle tự tính theo chu kỳ MMON ~60s, không cần tự trừ delta).
-- ------------------------------------------------------------
SELECT
  SUM(small_read_reqs + large_read_reqs)                       AS total_reads,
  SUM(small_write_reqs + large_write_reqs)                     AS total_writes,
  ROUND(SUM(small_read_megabytes + large_read_megabytes), 2)   AS read_mb,
  ROUND(SUM(small_write_megabytes + large_write_megabytes), 2) AS write_mb
FROM v$iostat_file
WHERE filetype_name IN ('Data File', 'Log File');

-- Latency trung bình (ms) — tính từ v$sysstat, là số TÍCH LŨY từ lúc
-- startup nên phải tự trừ 2 lần poll liên tiếp (xem collector.py: tính delta).
SELECT name, value
FROM v$sysstat
WHERE name IN (
  'physical reads', 'physical writes',
  'physical read total bytes', 'physical write total bytes',
  'physical read total multi block requests'
);

-- Cách khác lấy latency trực tiếp không cần tự trừ:
SELECT
  ROUND(SUM(single_block_read_time_cs) / NULLIF(SUM(single_block_read_count), 0) * 10, 2) AS avg_read_latency_ms
FROM v$file_histogram
WHERE wait_time_milli = (SELECT MIN(wait_time_milli) FROM v$file_histogram);
-- (nếu không có v$file_histogram đủ dữ liệu, dùng công thức delta ở collector)

-- Active sessions
SELECT COUNT(*) AS active_sessions
FROM v$session
WHERE status = 'ACTIVE' AND type = 'USER';


-- ------------------------------------------------------------
-- 2. Sơ đồ dòng chảy I/O (panel "Visual I/O flow")
-- Mỗi session hiện tại, nối theo chương trình & loại wait hiện tại
-- → map thẳng vào các node Client / Listener / Instance / Datafile
-- ------------------------------------------------------------
SELECT
  s.sid, s.serial#, s.username, s.program, s.machine,
  s.status, s.state,
  s.event                AS current_wait_event,
  s.wait_class,
  s.seconds_in_wait,
  p.spid                 AS os_pid
FROM v$session s
JOIN v$process p ON s.paddr = p.addr
WHERE s.type = 'USER'
ORDER BY s.wait_class, s.seconds_in_wait DESC;

-- Gộp theo wait_class để vẽ số "hạt" đang chảy vào mỗi node
SELECT wait_class, COUNT(*) AS session_count
FROM v$session
WHERE type = 'USER' AND status = 'ACTIVE'
GROUP BY wait_class
ORDER BY session_count DESC;


-- ------------------------------------------------------------
-- 3. Bottleneck / wait events (panel "Phát hiện nghẽn")
-- v$system_event là số TÍCH LŨY toàn instance từ lúc startup.
-- Phải tự trừ giữa 2 lần poll để ra "tốc độ chờ hiện tại" (xem collector.py).
-- ------------------------------------------------------------
SELECT
  event,
  total_waits,
  time_waited,                 -- đơn vị: centiseconds (1/100 giây), TÍCH LŨY
  wait_class
FROM v$system_event
WHERE wait_class NOT IN ('Idle', 'System I/O')
ORDER BY time_waited DESC
FETCH FIRST 15 ROWS ONLY;

-- Nếu muốn giá trị tức thời (không cần tự trừ), dùng v$session_wait
-- cho các session đang thực sự chờ ngay lúc query chạy:
SELECT event, wait_class, COUNT(*) AS waiting_sessions,
       ROUND(AVG(seconds_in_wait), 2) AS avg_seconds_in_wait
FROM v$session
WHERE wait_class != 'Idle' AND state = 'WAITING'
GROUP BY event, wait_class
ORDER BY waiting_sessions DESC;


-- ------------------------------------------------------------
-- 4. Replay lịch sử — KHÔNG dùng DBA_HIST_* nếu không chắc có
-- license Diagnostics Pack. Thay vào đó: tự lưu kết quả các query
-- trên (mục 1-3) vào bảng Postgres mỗi lần collector poll, rồi
-- API /replay đọc lại từ đó (xem db_timeseries.py + schema.sql).
--
-- Nếu CHẮC CHẮN đã mua Diagnostics Pack, có thể dùng thêm:
-- ------------------------------------------------------------
-- SELECT snap_id, begin_interval_time, end_interval_time
-- FROM dba_hist_snapshot ORDER BY snap_id DESC FETCH FIRST 50 ROWS ONLY;
--
-- SELECT sample_time, session_id, sql_id, event, wait_class, program
-- FROM dba_hist_active_sess_history
-- WHERE sample_time BETWEEN :from_ts AND :to_ts
-- ORDER BY sample_time;


-- ------------------------------------------------------------
-- 5. SQL đang chạy / SQL capture real-time (panel "Index Analyzer")
-- ------------------------------------------------------------
SELECT
  sql_id, sql_text, executions, elapsed_time / NULLIF(executions,0) / 1000 AS avg_elapsed_ms,
  buffer_gets, disk_reads, parsing_schema_name, last_active_time
FROM v$sql
WHERE parsing_schema_name NOT IN ('SYS', 'SYSTEM')
ORDER BY last_active_time DESC
FETCH FIRST 20 ROWS ONLY;

-- Theo session đang hoạt động (để biết chương trình nào gọi câu SQL nào)
SELECT s.program, s.sid, q.sql_id, q.sql_text, q.executions,
       ROUND(q.elapsed_time / NULLIF(q.executions,0) / 1000, 2) AS avg_elapsed_ms
FROM v$session s
JOIN v$sql q ON s.sql_id = q.sql_id
WHERE s.type = 'USER' AND s.status = 'ACTIVE';


-- ------------------------------------------------------------
-- 6. SQL Rewrite — so sánh Cost giữa các phương án (không cần Tuning Pack)
-- Chạy EXPLAIN PLAN cho từng biến thể rồi đọc PLAN_TABLE.
-- ------------------------------------------------------------
EXPLAIN PLAN SET STATEMENT_ID = 'variant_1' FOR
  SELECT u.user_id, u.username, d.data_type, d.purpose
  FROM common.ctl_data_uses d, iamgateway_uat.user_entity u
  WHERE d.user_id = u.user_id AND d.status = 'ACTIVE'
  ORDER BY d.created_date DESC;

SELECT id, operation, options, object_name, cost, cardinality
FROM plan_table
WHERE statement_id = 'variant_1'
ORDER BY id;

-- Dọn plan_table giữa các lần test
DELETE FROM plan_table WHERE statement_id = 'variant_1';

-- (Chỉ dùng DBMS_SQLTUNE nếu đã mua Tuning Pack:)
-- EXEC DBMS_SQLTUNE.CREATE_TUNING_TASK(sql_text => '...', task_name => 'rw1');
-- EXEC DBMS_SQLTUNE.EXECUTE_TUNING_TASK('rw1');
-- SELECT DBMS_SQLTUNE.REPORT_TUNING_TASK('rw1') FROM dual;


-- ------------------------------------------------------------
-- 7. Index Analyzer — what-if không cần Tuning Pack
-- Tạo index ở trạng thái UNUSABLE/INVISIBLE trên bản sao/test schema,
-- rồi bật tham số session để optimizer "coi như" index tồn tại khi EXPLAIN.
-- ------------------------------------------------------------
-- Bước 1: tạo index ẩn (không ảnh hưởng ứng dụng đang chạy)
CREATE INDEX common.idx_ctl_data_user_status
  ON common.ctl_data_uses (user_id, status) INVISIBLE;

-- Bước 2: bật session dùng được invisible index khi EXPLAIN
ALTER SESSION SET optimizer_use_invisible_indexes = TRUE;

EXPLAIN PLAN SET STATEMENT_ID = 'with_index' FOR
  SELECT /*+ INDEX(d idx_ctl_data_user_status) */ *
  FROM common.ctl_data_uses d
  WHERE d.user_id = :uid AND d.status = 'ACTIVE';

SELECT cost FROM plan_table WHERE statement_id = 'with_index' AND id = 0;

-- Bước 3: nếu không dùng, xóa lại index ẩn (không tốn chi phí duy trì nhiều
-- vì không ai dùng, nhưng vẫn chiếm dung lượng — nên dọn sau khi test xong)
DROP INDEX common.idx_ctl_data_user_status;


-- ============================================================
-- Quyền cần cấp cho user monitor_ro (chạy 1 lần, bằng DBA)
-- ============================================================
-- CREATE USER monitor_ro IDENTIFIED BY "<password>";
-- GRANT CREATE SESSION TO monitor_ro;
-- GRANT SELECT_CATALOG_ROLE TO monitor_ro;
-- GRANT SELECT ANY DICTIONARY TO monitor_ro;        -- để đọc v$sql, v$session mọi schema
-- -- Cho mục 7 (tạo/xóa index thử nghiệm), cấp thêm trên schema cụ thể, KHÔNG cấp toàn hệ thống:
-- GRANT CREATE ANY INDEX, DROP ANY INDEX TO monitor_ro;  -- cân nhắc kỹ, chỉ dùng ở UAT/test
