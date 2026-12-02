"""
Ghi/đọc dữ liệu time-series trên Postgres (dùng chung hạ tầng bvcmp_uat).
pip install "psycopg[binary]"
"""
import psycopg
import json
import logging
from datetime import datetime
from config import PG_DSN

log = logging.getLogger("oracle_monitor.db_timeseries")

_conn: psycopg.Connection | None = None


def get_conn() -> psycopg.Connection:
    global _conn
    if _conn is None or _conn.closed:
        _conn = psycopg.connect(PG_DSN, autocommit=True)
        log.info("Postgres connection established")
    return _conn


def write_metric(name: str, value: float, tags: dict | None = None, ts: datetime | None = None):
    conn = get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO monitor.metrics (ts, metric_name, value, tags) "
            "VALUES (COALESCE(%s, now()), %s, %s, %s)",
            (ts, name, value, json.dumps(tags or {})),
        )


def write_metrics_batch(rows: list[tuple]):
    """rows: list of (metric_name, value, tags_dict)"""
    conn = get_conn()
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO monitor.metrics (metric_name, value, tags) VALUES (%s, %s, %s)",
            [(name, value, json.dumps(tags or {})) for name, value, tags in rows],
        )


def write_incident(severity: str, title: str, detail: str = ""):
    conn = get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO monitor.incidents (severity, title, detail) VALUES (%s, %s, %s)",
            (severity, title, detail),
        )


def read_metric_range(name: str, ts_from: datetime, ts_to: datetime) -> list[dict]:
    conn = get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT ts, value, tags FROM monitor.metrics "
            "WHERE metric_name = %s AND ts BETWEEN %s AND %s ORDER BY ts",
            (name, ts_from, ts_to),
        )
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def read_incidents_range(ts_from: datetime, ts_to: datetime) -> list[dict]:
    conn = get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT ts, severity, title, detail FROM monitor.incidents "
            "WHERE ts BETWEEN %s AND %s ORDER BY ts",
            (ts_from, ts_to),
        )
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
