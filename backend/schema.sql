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

-- ============================================================
-- Mục 3-6: bảng phục vụ Connections/Automation/Schema Compare/Session+RBAC
-- ============================================================

-- Đăng ký nhiều CSDL/máy chủ (mục 3, 6) — password KHÔNG lưu ở đây, xem connections.py
CREATE TABLE IF NOT EXISTS monitor.connections (
  name       TEXT PRIMARY KEY,
  dsn        TEXT NOT NULL,
  username   TEXT NOT NULL,
  env        TEXT DEFAULT 'uat',
  note       TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Automation Designer: định nghĩa job và lịch sử chạy (mục 3)
CREATE TABLE IF NOT EXISTS monitor.automation_jobs (
  id             BIGSERIAL PRIMARY KEY,
  name           TEXT NOT NULL,
  targets        JSONB NOT NULL,       -- ["cdbims_prod","cdbims_uat"]
  steps          JSONB NOT NULL,       -- [{"type":"sql","sql":"..."}]
  schedule_cron  TEXT,                 -- vd '0 2 * * *', NULL = chạy thủ công
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS monitor.automation_job_runs (
  id       BIGSERIAL PRIMARY KEY,
  job_id   BIGINT NOT NULL REFERENCES monitor.automation_jobs(id),
  status   TEXT NOT NULL,
  results  JSONB NOT NULL,
  run_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_job_runs_job_id ON monitor.automation_job_runs (job_id, run_at DESC);

-- Schema/Data Compare: lưu snapshot DDL offline làm baseline (mục 4)
CREATE TABLE IF NOT EXISTS monitor.schema_snapshots (
  id            BIGSERIAL PRIMARY KEY,
  name          TEXT NOT NULL,
  schema_name   TEXT NOT NULL,
  source_target TEXT NOT NULL,
  ddl_map       JSONB NOT NULL,        -- {"TABLE::ORDERS": "CREATE TABLE ...", ...}
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_schema_snapshots_name ON monitor.schema_snapshots (name, created_at DESC);

-- Session Manager: audit mọi lần ngắt phiên (mục 6 — bắt buộc để truy vết)
CREATE TABLE IF NOT EXISTS monitor.session_kill_audit (
  id        BIGSERIAL PRIMARY KEY,
  sid       INT NOT NULL,
  serial    INT NOT NULL,
  actor     TEXT NOT NULL,
  reason    TEXT NOT NULL,
  killed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- RBAC riêng của công cụ, độc lập với quyền Oracle thật (mục 6)
CREATE TABLE IF NOT EXISTS monitor.rbac_users (
  username     TEXT PRIMARY KEY,
  display_name TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS monitor.rbac_permissions (
  username        TEXT NOT NULL REFERENCES monitor.rbac_users(username),
  connection_name TEXT NOT NULL REFERENCES monitor.connections(name),
  role            TEXT NOT NULL CHECK (role IN ('viewer','operator','admin')),
  PRIMARY KEY (username, connection_name)
);

-- Dọn dữ liệu cũ hơn RETENTION_DAYS — chạy định kỳ bằng cron/pg_cron,
-- hoặc gọi thủ công, thay :days bằng số ngày muốn giữ:
-- DELETE FROM monitor.metrics WHERE ts < now() - make_interval(days => :days);
