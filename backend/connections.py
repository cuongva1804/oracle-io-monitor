"""
Đăng ký nhiều kết nối CSDL (đa CSDL/máy chủ) — phục vụ mục 3 (Automation Designer
chạy trên nhiều CSDL) và mục 6 (quản lý tập trung nhiều CSDL/máy chủ).

Thông tin kết nối (trừ password) lưu ở Postgres; password lưu tách riêng qua biến môi
trường theo quy ước CONN_<name>_PASSWORD để không lưu plaintext trong DB.
"""
import os
import logging
import oracledb
import db_timeseries as ts

log = logging.getLogger("oracle_monitor.connections")

_pools: dict[str, oracledb.ConnectionPool] = {}


def register_connection(name: str, dsn: str, username: str, env: str = "uat", note: str = ""):
    """Đăng ký 1 CSDL mới vào danh mục (chưa kết nối ngay)."""
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO monitor.connections (name, dsn, username, env, note) "
            "VALUES (%s,%s,%s,%s,%s) "
            "ON CONFLICT (name) DO UPDATE SET dsn=EXCLUDED.dsn, username=EXCLUDED.username, "
            "env=EXCLUDED.env, note=EXCLUDED.note",
            (name, dsn, username, env, note),
        )


def list_connections() -> list[dict]:
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute("SELECT name, dsn, username, env, note, created_at FROM monitor.connections ORDER BY name")
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def _get_connection_row(name: str) -> dict:
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute("SELECT name, dsn, username FROM monitor.connections WHERE name=%s", (name,))
        row = cur.fetchone()
        if not row:
            raise ValueError(f"Kết nối '{name}' chưa được đăng ký")
        cols = [d.name for d in cur.description]
        return dict(zip(cols, row))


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
