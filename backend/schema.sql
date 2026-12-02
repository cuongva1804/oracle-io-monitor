-- Chạy 1 lần trên Postgres (ví dụ bvcmp_uat) để tạo schema lưu lịch sử
CREATE SCHEMA IF NOT EXISTS monitor;

-- Bảng chỉ số dạng time-series: 1 dòng = 1 metric tại 1 thời điểm
CREATE TABLE IF NOT EXISTS monitor.metrics (
  id          BIGSERIAL PRIMARY KEY,
  ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
  metric_name TEXT NOT NULL,          -- 'iops_read','iops_write','latency_ms','active_sessions',...
  value       NUMERIC NOT NULL,
  tags        JSONB                  -- {'wait_class': 'User I/O', 'program': 'IMSWEBAPI.DLL'}
);
CREATE INDEX IF NOT EXISTS idx_metrics_name_ts ON monitor.metrics (metric_name, ts DESC);

-- Bảng sự cố/incident phát hiện được (để đánh dấu trên timeline replay)
CREATE TABLE IF NOT EXISTS monitor.incidents (
  id          BIGSERIAL PRIMARY KEY,
  ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
  severity    TEXT NOT NULL,          -- 'warn' | 'crit'
  title       TEXT NOT NULL,
  detail      TEXT
);
CREATE INDEX IF NOT EXISTS idx_incidents_ts ON monitor.incidents (ts DESC);

-- Nếu dùng TimescaleDB (tùy chọn, không bắt buộc):
-- SELECT create_hypertable('monitor.metrics', 'ts', if_not_exists => TRUE);

-- Dọn dữ liệu cũ hơn RETENTION_DAYS — chạy định kỳ bằng cron/pg_cron,
-- hoặc gọi thủ công, thay :days bằng số ngày muốn giữ:
-- DELETE FROM monitor.metrics WHERE ts < now() - make_interval(days => :days);
