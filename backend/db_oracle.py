"""
Kết nối Oracle bằng python-oracledb (thin mode, không cần Oracle Client).
pip install python-oracledb
"""
import oracledb
import logging
import re
from config import (ORACLE_USER, ORACLE_PASSWORD, ORACLE_DSN, ORACLE_POOL_MIN, ORACLE_POOL_MAX,
                    ORACLE_DISABLE_OOB)

log = logging.getLogger("oracle_monitor.db_oracle")

_pool: oracledb.ConnectionPool | None = None


def init_pool():
    global _pool
    if _pool is None:
        _pool = oracledb.create_pool(
            user=ORACLE_USER,
            password=ORACLE_PASSWORD,
            dsn=ORACLE_DSN,
            min=ORACLE_POOL_MIN,
            max=ORACLE_POOL_MAX,
            increment=1,
            disable_oob=ORACLE_DISABLE_OOB,
        )
        log.info("Oracle connection pool initialized: %s", ORACLE_DSN)
    return _pool


def _fetch_all(sql: str, params: dict | None = None) -> list[dict]:
    pool = init_pool()
    with pool.acquire() as conn:
        cur = conn.cursor()
        cur.execute(sql, params or {})
        cols = [c[0].lower() for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


# ---------------------------------------------------------------
# Các hàm tương ứng với từng mục trong oracle_queries.sql
# ---------------------------------------------------------------

def get_iostat_summary() -> dict:
    rows = _fetch_all("""
        SELECT
          SUM(small_read_reqs + large_read_reqs)  AS total_reads,
          SUM(small_write_reqs + large_write_reqs) AS total_writes,
          ROUND(SUM(small_read_megabytes + large_read_megabytes), 2)  AS read_mb,
          ROUND(SUM(small_write_megabytes + large_write_megabytes), 2) AS write_mb
        FROM v$iostat_file
        WHERE filetype_name IN ('Data File', 'Log File')
    """)
    return rows[0] if rows else {}


def get_sysstat_counters() -> dict:
    """Trả về counter TÍCH LŨY — collector.py tự tính delta giữa 2 lần gọi."""
    rows = _fetch_all("""
        SELECT name, value FROM v$sysstat
        WHERE name IN ('physical reads','physical writes',
                        'physical read total bytes','physical write total bytes')
    """)
    return {r["name"]: r["value"] for r in rows}


def get_active_session_count() -> int:
    rows = _fetch_all("""
        SELECT COUNT(*) AS c FROM v$session WHERE status='ACTIVE' AND type='USER'
    """)
    return rows[0]["c"] if rows else 0


def get_session_flow() -> list[dict]:
    """Dữ liệu cho sơ đồ dòng chảy I/O: session hiện tại + wait_class."""
    return _fetch_all("""
        SELECT s.sid, s.username, s.program, s.machine, s.status,
               s.event AS current_wait_event, s.wait_class, s.seconds_in_wait
        FROM v$session s
        WHERE s.type = 'USER'
        ORDER BY s.wait_class, s.seconds_in_wait DESC
    """)


def get_wait_events_cumulative() -> list[dict]:
    """TÍCH LŨY từ startup — collector.py tự trừ giữa 2 lần poll để ra tốc độ."""
    return _fetch_all("""
        SELECT event, total_waits, time_waited, wait_class
        FROM v$system_event
        WHERE wait_class NOT IN ('Idle','System I/O')
        ORDER BY time_waited DESC
        FETCH FIRST 15 ROWS ONLY
    """)


def get_top_sql(limit: int = 20) -> list[dict]:
    return _fetch_all("""
        SELECT sql_id, sql_text, executions,
               ROUND(elapsed_time / NULLIF(executions,0) / 1000, 2) AS avg_elapsed_ms,
               buffer_gets, parsing_schema_name
        FROM v$sql
        WHERE parsing_schema_name NOT IN ('SYS','SYSTEM')
        ORDER BY last_active_time DESC
        FETCH FIRST :lim ROWS ONLY
    """, {"lim": limit})


_STATEMENT_ID_RE = re.compile(r"^[A-Za-z0-9_]{1,30}$")


def explain_cost(sql_text: str, statement_id: str, pool=None) -> int | None:
    """Chạy EXPLAIN PLAN cho 1 câu SQL, trả về cost. Dùng cho module SQL Rewrite.

    Oracle không cho bind variable ở `SET STATEMENT_ID` (ORA-01780: string literal required),
    nên statement_id được ghép thẳng vào câu lệnh. Vì vậy chỉ chấp nhận ký tự an toàn."""
    if not _STATEMENT_ID_RE.match(statement_id):
        raise ValueError(f"statement_id không hợp lệ: {statement_id!r}")
    # Người dùng hay dán câu SQL kèm dấu ';' ở cuối -> EXPLAIN PLAN báo ORA-00933/ORA-00911
    sql_text = sql_text.strip().rstrip(";").rstrip()
    pool = pool or init_pool()  # mặc định CSDL chính; truyền pool khác để chạy trên target khác
    with pool.acquire() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM plan_table WHERE statement_id = :sid", {"sid": statement_id})
        cur.execute(f"EXPLAIN PLAN SET STATEMENT_ID = '{statement_id}' FOR {sql_text}")
        cur.execute("SELECT cost FROM plan_table WHERE statement_id = :sid AND id = 0",
                     {"sid": statement_id})
        row = cur.fetchone()
        conn.commit()
        return row[0] if row else None


def whatif_index(sql_before: str, create_index_ddl: str, sql_after_with_hint: str,
                  drop_index_ddl: str) -> dict:
    """What-if index: đo cost trước, tạo invisible index tạm, đo cost sau, rồi xoá index.
    LƯU Ý: user chạy hàm này cần quyền CREATE/DROP INDEX trên schema đích — monitor_ro
    chỉ nên có quyền này ở UAT/test, cân nhắc kỹ trước khi dùng trên production."""
    pool = init_pool()
    with pool.acquire() as conn:
        cur = conn.cursor()

        cur.execute("DELETE FROM plan_table WHERE statement_id = 'whatif_before'")
        cur.execute(f"EXPLAIN PLAN SET STATEMENT_ID = 'whatif_before' FOR {sql_before}")
        cur.execute("SELECT cost FROM plan_table WHERE statement_id = 'whatif_before' AND id = 0")
        row = cur.fetchone()
        before_cost = row[0] if row else None

        created = False
        after_cost = None
        try:
            cur.execute(create_index_ddl)
            created = True
            cur.execute("ALTER SESSION SET optimizer_use_invisible_indexes = TRUE")
            cur.execute("DELETE FROM plan_table WHERE statement_id = 'whatif_after'")
            cur.execute(f"EXPLAIN PLAN SET STATEMENT_ID = 'whatif_after' FOR {sql_after_with_hint}")
            cur.execute("SELECT cost FROM plan_table WHERE statement_id = 'whatif_after' AND id = 0")
            row = cur.fetchone()
            after_cost = row[0] if row else None
        finally:
            if created:
                try:
                    cur.execute(drop_index_ddl)
                except Exception:
                    log.exception("Không xoá được index tạm '%s' — cần dọn tay!", create_index_ddl)
            conn.commit()

        return {"before_cost": before_cost, "after_cost": after_cost}
