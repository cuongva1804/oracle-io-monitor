"""
Lớp lưu trữ cho toàn bộ project — TẠM dùng SQLite thay Postgres để không cần cài
đặt DB server riêng. File được tự tạo tại SQLITE_PATH (xem config.py) khi gọi
init_db() lần đầu; không cần chạy schema.sql thủ công nữa.

Nếu sau này cần quay lại Postgres (nhiều người dùng đồng thời, muốn tách server
lưu trữ riêng), chỉ cần viết lại module này với cùng tên hàm — phần còn lại của
project gọi qua các hàm ở đây, không query SQL trực tiếp ở nơi khác... (ngoại trừ
một số câu SQL đặc thù còn nằm trong automation_designer.py/connections.py/
schema_compare.py/session_manager.py do đặc thù nghiệp vụ của từng module).
"""
import json
import logging
import sqlite3
import threading
from datetime import datetime, timezone

from config import SQLITE_PATH

log = logging.getLogger("oracle_monitor.db_store")

_lock = threading.Lock()  # sqlite3 không an toàn luồng nếu dùng chung 1 connection


def get_conn() -> sqlite3.Connection:
    """Mở 1 connection mới mỗi lần gọi — đơn giản, đủ dùng ở quy mô giám sát 1 instance.
    PRAGMA foreign_keys bật để các ràng buộc FK (automation_job_runs -> automation_jobs,
    rbac_permissions -> rbac_users/connections) được kiểm tra."""
    conn = sqlite3.connect(SQLITE_PATH, timeout=10)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Tạo toàn bộ bảng nếu chưa có — gọi 1 lần lúc backend khởi động (xem main.py)."""
    with _lock, get_conn() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS metrics (
          id          INTEGER PRIMARY KEY AUTOINCREMENT,
          ts          TEXT NOT NULL,
          metric_name TEXT NOT NULL,
          value       REAL NOT NULL,
          tags        TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_metrics_name_ts ON metrics (metric_name, ts DESC);

        CREATE TABLE IF NOT EXISTS incidents (
          id       INTEGER PRIMARY KEY AUTOINCREMENT,
          ts       TEXT NOT NULL,
          severity TEXT NOT NULL,
          title    TEXT NOT NULL,
          detail   TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_incidents_ts ON incidents (ts DESC);

        CREATE TABLE IF NOT EXISTS connections (
          name       TEXT PRIMARY KEY,
          dsn        TEXT NOT NULL,
          username   TEXT NOT NULL,
          env        TEXT DEFAULT 'uat',
          note       TEXT,
          created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS automation_jobs (
          id            INTEGER PRIMARY KEY AUTOINCREMENT,
          name          TEXT NOT NULL,
          targets       TEXT NOT NULL,
          steps         TEXT NOT NULL,
          schedule_cron TEXT,
          created_at    TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS automation_job_runs (
          id      INTEGER PRIMARY KEY AUTOINCREMENT,
          job_id  INTEGER NOT NULL REFERENCES automation_jobs(id),
          status  TEXT NOT NULL,
          results TEXT NOT NULL,
          run_at  TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_job_runs_job_id ON automation_job_runs (job_id, run_at DESC);

        CREATE TABLE IF NOT EXISTS schema_snapshots (
          id            INTEGER PRIMARY KEY AUTOINCREMENT,
          name          TEXT NOT NULL,
          schema_name   TEXT NOT NULL,
          source_target TEXT NOT NULL,
          ddl_map       TEXT NOT NULL,
          created_at    TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_schema_snapshots_name ON schema_snapshots (name, created_at DESC);

        CREATE TABLE IF NOT EXISTS session_kill_audit (
          id        INTEGER PRIMARY KEY AUTOINCREMENT,
          sid       INTEGER NOT NULL,
          serial    INTEGER NOT NULL,
          actor     TEXT NOT NULL,
          reason    TEXT NOT NULL,
          killed_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS rbac_users (
          username     TEXT PRIMARY KEY,
          display_name TEXT,
          created_at   TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS rbac_permissions (
          username        TEXT NOT NULL REFERENCES rbac_users(username),
          connection_name TEXT NOT NULL REFERENCES connections(name),
          role            TEXT NOT NULL CHECK (role IN ('viewer','operator','admin')),
          PRIMARY KEY (username, connection_name)
        );

        -- API token (xem auth.py) — chỉ lưu SHA-256, không lưu token gốc
        CREATE TABLE IF NOT EXISTS api_tokens (
          id           INTEGER PRIMARY KEY AUTOINCREMENT,
          token_hash   TEXT NOT NULL UNIQUE,
          username     TEXT NOT NULL REFERENCES rbac_users(username),
          label        TEXT,
          created_at   TEXT NOT NULL,
          expires_at   TEXT,
          last_used_at TEXT,
          revoked_at   TEXT
        );

        -- Nhật ký tạo schema mẫu (setup_sample_schema.py), hiển thị ở tab SQL Rewrite
        CREATE TABLE IF NOT EXISTS sample_setup_log (
          id            INTEGER PRIMARY KEY AUTOINCREMENT,
          run_id        TEXT NOT NULL,
          step_no       INTEGER NOT NULL,
          title         TEXT NOT NULL,
          sql_text      TEXT NOT NULL,
          status        TEXT NOT NULL,
          rows_affected INTEGER,
          elapsed_ms    INTEGER,
          error         TEXT,
          ran_at        TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_sample_setup_run ON sample_setup_log (run_id, step_no);
        """)
    log.info("SQLite store sẵn sàng tại %s", SQLITE_PATH)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------
# Metrics / incidents — dùng bởi collector.py và main.py (mục 1)
# ---------------------------------------------------------------

def write_metric(name: str, value: float, tags: dict | None = None, ts: str | None = None):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO metrics (ts, metric_name, value, tags) VALUES (?,?,?,?)",
            (ts or _now(), name, value, json.dumps(tags or {})),
        )


def write_metrics_batch(rows: list[tuple]):
    """rows: list of (metric_name, value, tags_dict)"""
    now = _now()
    with get_conn() as conn:
        conn.executemany(
            "INSERT INTO metrics (ts, metric_name, value, tags) VALUES (?,?,?,?)",
            [(now, name, value, json.dumps(tags or {})) for name, value, tags in rows],
        )


def write_incident(severity: str, title: str, detail: str = ""):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO incidents (ts, severity, title, detail) VALUES (?,?,?,?)",
            (_now(), severity, title, detail),
        )


def read_metric_range(name: str, ts_from: datetime, ts_to: datetime) -> list[dict]:
    with get_conn() as conn:
        cur = conn.execute(
            "SELECT ts, value, tags FROM metrics WHERE metric_name=? AND ts BETWEEN ? AND ? ORDER BY ts",
            (name, ts_from.isoformat(), ts_to.isoformat()),
        )
        return [
            {"ts": datetime.fromisoformat(r["ts"]), "value": r["value"], "tags": json.loads(r["tags"] or "{}")}
            for r in cur.fetchall()
        ]


def read_incidents_range(ts_from: datetime, ts_to: datetime) -> list[dict]:
    with get_conn() as conn:
        cur = conn.execute(
            "SELECT ts, severity, title, detail FROM incidents WHERE ts BETWEEN ? AND ? ORDER BY ts",
            (ts_from.isoformat(), ts_to.isoformat()),
        )
        return [dict(r) for r in cur.fetchall()]
