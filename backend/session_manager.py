"""
Mục 6: Quản lý phiên và môi trường đa máy chủ.

- Session Browser: liệt kê v$session kèm thông tin blocker/blocked (ai đang khóa ai).
- Kill session: cần user có quyền ALTER SYSTEM — KHÔNG cấp cho monitor_ro (chỉ đọc),
  phải dùng 1 user/role riêng có quyền cao hơn, và MỌI thao tác kill phải được ghi log
  (ai bấm, lúc nào, session nào) — xem audit_kill_session().
- RBAC riêng của công cụ: độc lập với quyền Oracle thật, quyết định ai trong tổ chức được
  xem/thao tác CSDL nào qua giao diện này. Lưu ở Postgres (monitor.rbac_*).
"""
import logging
from datetime import datetime

import db_oracle
import db_timeseries as ts

log = logging.getLogger("oracle_monitor.session_manager")


# ---------------------------------------------------------------
# Session Browser nâng cao
# ---------------------------------------------------------------

def list_sessions_with_locks() -> list[dict]:
    """Session hiện tại, kèm cờ is_blocker/is_blocked và ai đang chờ ai."""
    return db_oracle._fetch_all("""
        SELECT
          s.sid, s.serial#, s.username, s.program, s.machine, s.status, s.event,
          s.seconds_in_wait,
          CASE WHEN EXISTS (
            SELECT 1 FROM v$lock l2 WHERE l2.block > 0 AND l2.sid = s.sid
          ) THEN 1 ELSE 0 END AS is_blocker,
          bs.sid AS blocking_sid, bs.serial# AS blocking_serial
        FROM v$session s
        LEFT JOIN v$session bs ON bs.sid = (
          SELECT blocking_session FROM v$session b WHERE b.sid = s.sid AND b.blocking_session IS NOT NULL
        )
        WHERE s.type = 'USER'
        ORDER BY is_blocker DESC, s.seconds_in_wait DESC
    """)


def blocking_tree() -> list[dict]:
    """Chuỗi session đang khóa nhau — dùng DBA_BLOCKERS/DBA_WAITERS nếu có quyền,
    nếu không thì tự join v$session.blocking_session (đủ cho đa số trường hợp)."""
    return db_oracle._fetch_all("""
        SELECT sid, serial#, username, blocking_session, program, event, seconds_in_wait
        FROM v$session
        WHERE blocking_session IS NOT NULL OR sid IN (
          SELECT DISTINCT blocking_session FROM v$session WHERE blocking_session IS NOT NULL
        )
        ORDER BY blocking_session NULLS FIRST
    """)


def kill_session(sid: int, serial: int, actor: str, reason: str, immediate: bool = True):
    """Ngắt 1 phiên. BẮT BUỘC ghi actor + reason để audit — không cho phép kill ẩn danh.
    Cần user chạy hàm này có quyền ALTER SYSTEM (không phải monitor_ro)."""
    if not actor or not reason:
        raise ValueError("Phải cung cấp actor và reason để kill session (yêu cầu audit)")

    pool = db_oracle.init_pool()  # LƯU Ý: đổi sang pool của user có quyền ALTER SYSTEM trong triển khai thật
    with pool.acquire() as conn:
        cur = conn.cursor()
        mode = "IMMEDIATE" if immediate else ""
        cur.execute(f"ALTER SYSTEM KILL SESSION '{sid},{serial}' {mode}")
        conn.commit()

    _audit_kill_session(sid, serial, actor, reason)
    log.warning("Session %s,%s bị ngắt bởi %s — lý do: %s", sid, serial, actor, reason)


def _audit_kill_session(sid: int, serial: int, actor: str, reason: str):
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO monitor.session_kill_audit (sid, serial, actor, reason, killed_at) "
            "VALUES (%s,%s,%s,%s,%s)",
            (sid, serial, actor, reason, datetime.utcnow()),
        )


def kill_audit_history(limit: int = 50) -> list[dict]:
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT sid, serial, actor, reason, killed_at FROM monitor.session_kill_audit "
            "ORDER BY killed_at DESC LIMIT %s", (limit,),
        )
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


# ---------------------------------------------------------------
# RBAC riêng của công cụ (độc lập Oracle, áp dụng cho nhiều CSDL/máy chủ)
# ---------------------------------------------------------------

def create_user(username: str, display_name: str):
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO monitor.rbac_users (username, display_name) VALUES (%s,%s) "
            "ON CONFLICT (username) DO UPDATE SET display_name=EXCLUDED.display_name",
            (username, display_name),
        )


def grant_permission(username: str, connection_name: str, role: str):
    """role: 'viewer' (chỉ xem) | 'operator' (xem + kill session + chạy automation job) | 'admin'."""
    if role not in ("viewer", "operator", "admin"):
        raise ValueError("role phải là viewer/operator/admin")
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO monitor.rbac_permissions (username, connection_name, role) VALUES (%s,%s,%s) "
            "ON CONFLICT (username, connection_name) DO UPDATE SET role=EXCLUDED.role",
            (username, connection_name, role),
        )


def check_permission(username: str, connection_name: str, required_role: str) -> bool:
    """required_role: role tối thiểu cần có. Thứ tự quyền: viewer < operator < admin."""
    order = {"viewer": 0, "operator": 1, "admin": 2}
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT role FROM monitor.rbac_permissions WHERE username=%s AND connection_name=%s",
            (username, connection_name),
        )
        row = cur.fetchone()
    if not row:
        return False
    return order.get(row[0], -1) >= order.get(required_role, 99)


def list_permissions(username: str) -> list[dict]:
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT connection_name, role FROM monitor.rbac_permissions WHERE username=%s",
            (username,),
        )
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
