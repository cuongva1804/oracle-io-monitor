"""
Tạo schema mẫu APPUSER.ORDERS (1000 dòng ngẫu nhiên) để thử module SQL Rewrite / Index Analyzer.

Mỗi bước (câu lệnh, trạng thái, số dòng, thời gian, lỗi) được ghi vào bảng SQLite
`sample_setup_log`; tab "SQL Rewrite" trên dashboard đọc lại qua API GET /sample/setup-log.

Cần user có quyền DBA (CREATE USER, GRANT, CREATE ANY TABLE...) trên PDB đích. Mật khẩu KHÔNG
nhận qua tham số dòng lệnh (lộ trong `ps`/history) — đọc từ file thông tin đăng nhập hoặc biến
môi trường:

    # File dạng "Username: ...\\nPassword: ..." (như secrets/dbadmin-credentials.txt)
    python setup_sample_schema.py --credentials-file /đường/dẫn/dbadmin-credentials.txt

    # Hoặc qua biến môi trường
    SAMPLE_DBA_USER=system SAMPLE_DBA_PASSWORD=... python setup_sample_schema.py

    # Tạo lại từ đầu (DROP USER APPUSER CASCADE trước)
    python setup_sample_schema.py --credentials-file ... --drop-existing
"""
import argparse
import os
import re
import secrets
import string
import sys
import time
from datetime import datetime, timezone

import oracledb

import db_store as ts
from config import ORACLE_DISABLE_OOB, ORACLE_USER

DEFAULT_DSN = "127.0.0.1:1521/ORCLPDB1"
ROW_COUNT = 1000


def build_steps(monitor_user: str, app_password: str) -> list[dict]:
    """Danh sách bước tạo schema. `display` là câu lệnh hiển thị trên giao diện (đã che mật khẩu)."""
    create_user = ("CREATE USER appuser IDENTIFIED BY \"{pw}\"\n"
                   "  DEFAULT TABLESPACE users\n"
                   "  QUOTA UNLIMITED ON users")
    insert_sql = f"""INSERT INTO appuser.orders
  (order_id, customer_id, order_date, status, amount, region)
SELECT
  LEVEL,
  TRUNC(DBMS_RANDOM.VALUE(1, 201)),
  TRUNC(SYSDATE) - TRUNC(DBMS_RANDOM.VALUE(0, 365)),
  CASE TRUNC(DBMS_RANDOM.VALUE(0, 4))
    WHEN 0 THEN 'NEW' WHEN 1 THEN 'PAID'
    WHEN 2 THEN 'SHIPPED' ELSE 'CANCELLED' END,
  ROUND(DBMS_RANDOM.VALUE(10, 5000), 2),
  CASE TRUNC(DBMS_RANDOM.VALUE(0, 3))
    WHEN 0 THEN 'NORTH' WHEN 1 THEN 'CENTRAL' ELSE 'SOUTH' END
FROM dual
CONNECT BY LEVEL <= {ROW_COUNT}"""
    return [
        {"title": "Tạo user/schema APPUSER",
         "sql": create_user.format(pw=app_password),
         "display": create_user.format(pw="********")},
        {"title": "Cấp quyền cho APPUSER",
         "sql": "GRANT CREATE SESSION, CREATE TABLE TO appuser"},
        {"title": "Tạo bảng APPUSER.ORDERS",
         "sql": """CREATE TABLE appuser.orders (
  order_id    NUMBER        CONSTRAINT orders_pk PRIMARY KEY,
  customer_id NUMBER        NOT NULL,
  order_date  DATE          NOT NULL,
  status      VARCHAR2(20)  NOT NULL,
  amount      NUMBER(12,2)  NOT NULL,
  region      VARCHAR2(20)  NOT NULL
)"""},
        {"title": f"Insert {ROW_COUNT} dòng dữ liệu ngẫu nhiên", "sql": insert_sql},
        {"title": "Commit", "sql": "COMMIT"},
        {"title": "Tạo index theo customer_id",
         "sql": "CREATE INDEX appuser.idx_orders_customer ON appuser.orders (customer_id)"},
        {"title": "Thu thập thống kê cho optimizer",
         "sql": "BEGIN DBMS_STATS.GATHER_TABLE_STATS('APPUSER', 'ORDERS', cascade => TRUE); END;"},
        {"title": f"Cho {monitor_user} đọc bảng (cần để EXPLAIN PLAN)",
         "sql": f'GRANT SELECT ON appuser.orders TO "{monitor_user}"'},
        {"title": "Kiểm tra số dòng", "sql": "SELECT COUNT(*) FROM appuser.orders", "query": True},
    ]


def read_credentials_file(path: str) -> tuple[str, str]:
    user = password = None
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"\s*(user(?:name)?|password)\s*[:=]\s*(.+?)\s*$", line, re.I)
            if not m:
                continue
            if m.group(1).lower().startswith("user"):
                user = m.group(2)
            else:
                password = m.group(2)
    if not user or not password:
        raise ValueError(f"Không tìm thấy dòng 'Username:' và 'Password:' trong {path}")
    return user, password


def _random_password(n: int = 20) -> str:
    alphabet = string.ascii_letters + string.digits
    # Oracle yêu cầu mật khẩu bắt đầu bằng chữ cái
    return secrets.choice(string.ascii_letters) + "".join(secrets.choice(alphabet) for _ in range(n - 1))


def _log_step(run_id: str, no: int, step: dict, status: str, rows, elapsed_ms: int, error: str | None):
    with ts.get_conn() as conn:
        conn.execute(
            "INSERT INTO sample_setup_log (run_id, step_no, title, sql_text, status, rows_affected, "
            "elapsed_ms, error, ran_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (run_id, no, step["title"], step.get("display", step["sql"]), status, rows, elapsed_ms,
             error, datetime.now(timezone.utc).isoformat()),
        )


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Tạo schema mẫu APPUSER.ORDERS")
    p.add_argument("--credentials-file", help="File chứa 'Username:' và 'Password:' của user DBA")
    p.add_argument("--dsn", default=os.environ.get("SAMPLE_DBA_DSN", DEFAULT_DSN),
                   help=f"DSN của PDB đích (mặc định {DEFAULT_DSN})")
    p.add_argument("--drop-existing", action="store_true", help="DROP USER APPUSER CASCADE trước khi tạo")
    args = p.parse_args(argv)

    ts.init_db()
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    if args.credentials_file:
        try:
            dba_user, dba_password = read_credentials_file(args.credentials_file)
        except (OSError, ValueError) as e:
            _log_step(run_id, 0, {"title": "Đọc file thông tin đăng nhập DBA", "sql": "-- " + args.credentials_file},
                      "error", None, 0, str(e))
            print(f"[error  ] Đọc file thông tin đăng nhập: {e}", file=sys.stderr)
            return 1
    else:
        dba_user = os.environ.get("SAMPLE_DBA_USER")
        dba_password = os.environ.get("SAMPLE_DBA_PASSWORD")
        if not dba_user or not dba_password:
            p.error("Cần --credentials-file hoặc biến môi trường SAMPLE_DBA_USER/SAMPLE_DBA_PASSWORD")

    connect_kwargs = dict(user=dba_user, password=dba_password, dsn=args.dsn, disable_oob=ORACLE_DISABLE_OOB)
    if dba_user.upper() == "SYS":
        connect_kwargs["mode"] = oracledb.AUTH_MODE_SYSDBA

    steps = build_steps(ORACLE_USER, _random_password())
    if args.drop_existing:
        steps.insert(0, {"title": "Xoá APPUSER cũ (nếu có)", "sql": "DROP USER appuser CASCADE",
                         "ignore": ("ORA-01918",)})  # ORA-01918: user does not exist

    print(f"Kết nối {args.dsn} bằng user {dba_user} ...")
    t0 = time.perf_counter()
    try:
        conn = oracledb.connect(**connect_kwargs)
    except oracledb.Error as e:
        error = str(e).splitlines()[0]
        _log_step(run_id, 0, {"title": f"Kết nối {args.dsn} bằng user {dba_user}", "sql": f"-- connect {dba_user}@{args.dsn}"},
                  "error", None, int((time.perf_counter() - t0) * 1000), error)
        print(f"[error  ] Kết nối thất bại: {error}", file=sys.stderr)
        return 1
    cur = conn.cursor()
    ok = True
    for no, step in enumerate(steps, start=1):
        t0 = time.perf_counter()
        rows, status, error = None, "ok", None
        try:
            cur.execute(step["sql"])
            rows = cur.fetchone()[0] if step.get("query") else (cur.rowcount if cur.rowcount >= 0 else None)
        except oracledb.DatabaseError as e:
            error = str(e).splitlines()[0]
            status = "skipped" if error.startswith(step.get("ignore", ())) else "error"
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        _log_step(run_id, no, step, status, rows, elapsed_ms, error)
        print(f"[{status:7}] {no}. {step['title']}"
              + (f" — {rows} dòng" if rows is not None else "") + f" ({elapsed_ms} ms)"
              + (f" — {error}" if error else ""))
        if status == "error":
            ok = False
            break
    conn.close()
    if not ok:
        print("Dừng do lỗi. Nếu APPUSER đã tồn tại, chạy lại với --drop-existing.", file=sys.stderr)
        return 1
    print(f"Xong. run_id={run_id} — xem lại trên tab SQL Rewrite của dashboard.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
