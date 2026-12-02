"""
Đăng ký nhiều kết nối CSDL (đa CSDL/máy chủ) — phục vụ mục 3 (Automation Designer
chạy trên nhiều CSDL) và mục 6 (quản lý tập trung nhiều CSDL/máy chủ).

Thông tin kết nối (trừ password) lưu ở SQLite; password lưu tách riêng qua biến môi
trường theo quy ước CONN_<name>_PASSWORD để không lưu plaintext trong DB.
"""
import os
import logging
from datetime import datetime, timezone

import oracledb
import db_store as ts
from config import ORACLE_DISABLE_OOB

log = logging.getLogger("oracle_monitor.connections")

_pools: dict[str, oracledb.ConnectionPool] = {}


def register_connection(name: str, dsn: str, username: str, env: str = "uat", note: str = ""):
    """Đăng ký 1 CSDL mới vào danh mục (chưa kết nối ngay)."""
    with ts.get_conn() as conn:
        conn.execute(
            "INSERT INTO connections (name, dsn, username, env, note, created_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET dsn=excluded.dsn, username=excluded.username, "
            "env=excluded.env, note=excluded.note",
            (name, dsn, username, env, note, datetime.now(timezone.utc).isoformat()),
        )


def list_connections() -> list[dict]:
    with ts.get_conn() as conn:
        cur = conn.execute("SELECT name, dsn, username, env, note, created_at FROM connections ORDER BY name")
        return [dict(r) for r in cur.fetchall()]


def _get_connection_row(name: str) -> dict:
    with ts.get_conn() as conn:
        cur = conn.execute("SELECT name, dsn, username FROM connections WHERE name=?", (name,))
        row = cur.fetchone()
        if not row:
            raise ValueError(f"Kết nối '{name}' chưa được đăng ký")
        return dict(row)


def get_pool(name: str) -> oracledb.ConnectionPool:
    """Lấy (hoặc tạo mới) connection pool cho 1 target đã đăng ký.
    Password đọc từ biến môi trường CONN_<NAME>_PASSWORD, không lưu trong DB."""
    if name in _pools:
        return _pools[name]

    row = _get_connection_row(name)
    env_key = f"CONN_{name.upper()}_PASSWORD"
    password = os.environ.get(env_key)
    if not password:
        raise RuntimeError(f"Thiếu biến môi trường {env_key} cho kết nối '{name}'")

    pool = oracledb.create_pool(
        user=row["username"], password=password, dsn=row["dsn"], min=1, max=3,
        disable_oob=ORACLE_DISABLE_OOB,
    )
    _pools[name] = pool
    log.info("Đã tạo pool cho kết nối '%s' (%s)", name, row["dsn"])
    return pool


def run_query(target: str, sql: str, params: dict | None = None) -> list[dict]:
    pool = get_pool(target)
    with pool.acquire() as conn:
        cur = conn.cursor()
        cur.execute(sql, params or {})
        if cur.description is None:
            conn.commit()
            return []
        cols = [c[0].lower() for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]
