"""
API layer: REST + WebSocket cho frontend dashboard (thay cho dữ liệu mock trong artifact demo).
Chạy: uvicorn main:app --host 0.0.0.0 --port 8080

Mọi endpoint (trừ /docs, /openapi.json) đều yêu cầu header `Authorization: Bearer <token>`
và role tối thiểu tương ứng — xem auth.py và bảng phân quyền trong backend/README.md.
"""
import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import Depends, FastAPI, WebSocket, WebSocketDisconnect, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import oracledb

import auth
import db_oracle
import db_store as ts
import collector
import object_manager
import automation_designer
import schema_compare
import health_check
import session_manager
import connections as conn_registry
from auth import current_user, ensure_role, require
from config import CORS_ORIGINS, PRIMARY_CONNECTION_NAME

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("oracle_monitor.api")

_scheduler = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _scheduler
    ts.init_db()  # tự tạo file SQLite + toàn bộ bảng nếu chưa có, không cần chạy schema.sql tay
    auth.ensure_primary_connection()  # để cấp quyền RBAC được trên CSDL chính
    db_oracle.init_pool()
    _scheduler = collector.start_scheduler()
    automation_designer.init_scheduler(_scheduler)  # dùng chung scheduler cho automation jobs
    yield
    if _scheduler:
        _scheduler.shutdown()


app = FastAPI(title="Oracle I/O Monitor API", lifespan=lifespan)

# Cho phép frontend (file tĩnh, có thể mở từ origin khác) gọi API.
# Đặt CORS_ORIGINS trong .env về domain thật trước khi đưa lên production.
# Xác thực dùng header Authorization (không dùng cookie) nên không bật allow_credentials.
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)

viewer = require("viewer")
operator = require("operator")
admin = require("admin")


# ---------------------------------------------------------------
# Thông tin user hiện tại (frontend dùng để kiểm tra token)
# ---------------------------------------------------------------

@app.get("/auth/me")
def auth_me(username: str = Depends(current_user)):
    return {"username": username, "permissions": session_manager.list_permissions(username)}


# ---------------------------------------------------------------
# REST — snapshot hiện tại (panel KPI + Bottleneck)
# ---------------------------------------------------------------

@app.get("/metrics/live", dependencies=[Depends(viewer)])
def metrics_live():
    now = datetime.utcnow()
    window_start = now - timedelta(minutes=2)
    return {
        "active_sessions": _latest("active_sessions"),
        "iops_read": _latest("iops_read"),
        "iops_write": _latest("iops_write"),
        "wait_events": ts.read_metric_range("wait_event_ms", window_start, now),
    }


def _latest(metric_name: str):
    now = datetime.utcnow()
    rows = ts.read_metric_range(metric_name, now - timedelta(minutes=5), now)
    return rows[-1]["value"] if rows else None


# ---------------------------------------------------------------
# REST — sơ đồ dòng chảy I/O (đọc trực tiếp Oracle, không qua store)
# ---------------------------------------------------------------

@app.get("/flow", dependencies=[Depends(viewer)])
def flow():
    return db_oracle.get_session_flow()


# ---------------------------------------------------------------
# REST — replay lịch sử
# ---------------------------------------------------------------

@app.get("/replay", dependencies=[Depends(viewer)])
def replay(metric: str, hours: int = 24):
    now = datetime.utcnow()
    start = now - timedelta(hours=hours)
    return {
        "metrics": ts.read_metric_range(metric, start, now),
        "incidents": ts.read_incidents_range(start, now),
    }


# ---------------------------------------------------------------
# REST — SQL Rewrite (so sánh cost giữa các biến thể)
# ---------------------------------------------------------------

class RewriteCandidate(BaseModel):
    title: str
    sql_text: str


class RewriteRequest(BaseModel):
    candidates: list[RewriteCandidate]
    # Tên kết nối trong /connections để chạy EXPLAIN PLAN; bỏ trống = CSDL chính
    target: str | None = None


# EXPLAIN PLAN không thực thi câu lệnh nên chỉ cần viewer (trên CSDL được chọn)
@app.post("/analyze/rewrite")
def analyze_rewrite(req: RewriteRequest, username: str = Depends(current_user)):
    target = req.target or PRIMARY_CONNECTION_NAME
    ensure_role(username, target, "viewer")
    pool = None
    if target != PRIMARY_CONNECTION_NAME:
        try:
            pool = conn_registry.get_pool(target)
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))
    # Mỗi phương án chạy độc lập: 1 câu lỗi (sai cú pháp, bảng không tồn tại...) chỉ đánh dấu
    # lỗi cho phương án đó, không làm hỏng cả request.
    results = []
    for i, c in enumerate(req.candidates):
        try:
            cost = db_oracle.explain_cost(c.sql_text, statement_id=f"rw_{i}", pool=pool)
            results.append({"title": c.title, "sql_text": c.sql_text, "cost": cost, "error": None})
        except oracledb.DatabaseError as e:
            msg = str(e).splitlines()[0]
            log.info("EXPLAIN PLAN lỗi cho phương án '%s': %s", c.title, msg)
            results.append({"title": c.title, "sql_text": c.sql_text, "cost": None, "error": msg})
    results.sort(key=lambda r: (r["cost"] is None, r["cost"] or 0))
    best = results[0] if results and results[0]["cost"] is not None else None
    return {"best": best, "all": results}


@app.get("/sample/setup-log", dependencies=[Depends(viewer)])
def api_sample_setup_log():
    """Các bước của lần chạy setup_sample_schema.py gần nhất (tạo APPUSER.ORDERS)."""
    with ts.get_conn() as conn:
        row = conn.execute("SELECT run_id FROM sample_setup_log ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return {"run_id": None, "steps": []}
        steps = conn.execute(
            "SELECT step_no, title, sql_text, status, rows_affected, elapsed_ms, error, ran_at "
            "FROM sample_setup_log WHERE run_id=? ORDER BY step_no", (row["run_id"],),
        ).fetchall()
    return {"run_id": row["run_id"], "steps": [dict(s) for s in steps]}


# ---------------------------------------------------------------
# REST — SQL capture real-time (panel Index Analyzer, dùng cho frontend demo)
# ---------------------------------------------------------------

@app.get("/sql/top-active", dependencies=[Depends(viewer)])
def api_top_sql(limit: int = 20):
    return db_oracle.get_top_sql(limit)


class IndexWhatifRequest(BaseModel):
    sql_before: str
    create_index_ddl: str
    sql_after_with_hint: str
    drop_index_ddl: str


# Chạy DDL tuỳ ý do client gửi lên (CREATE/DROP INDEX) -> chỉ admin
@app.post("/analyze/index-whatif")
def api_index_whatif(req: IndexWhatifRequest, username: str = Depends(admin)):
    log.warning("index-whatif bởi %s: %s", username, req.create_index_ddl[:200])
    return db_oracle.whatif_index(
        req.sql_before, req.create_index_ddl, req.sql_after_with_hint, req.drop_index_ddl
    )


# ---------------------------------------------------------------
# WebSocket — đẩy số liệu live cho dashboard (thay setInterval giả lập)
# Trình duyệt không gửi được header Authorization khi mở WebSocket -> token qua ?token=
# ---------------------------------------------------------------

@app.websocket("/ws/live")
async def ws_live(websocket: WebSocket, token: str | None = None):
    username = auth.resolve_token(token)
    if not username or not session_manager.check_permission(username, PRIMARY_CONNECTION_NAME, "viewer"):
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return
    await websocket.accept()
    try:
        while True:
            await websocket.send_json(metrics_live())
            await asyncio.sleep(5)
    except WebSocketDisconnect:
        log.info("WebSocket client disconnected")


# ===================================================================
# Mục 3 — Object Manager
# ===================================================================

@app.get("/objects", dependencies=[Depends(viewer)])
def api_list_objects(schema: str, object_type: str | None = None):
    return object_manager.list_objects(schema, object_type)


@app.get("/objects/ddl", dependencies=[Depends(viewer)])
def api_get_ddl(schema: str, object_name: str, object_type: str):
    return {"ddl": object_manager.get_ddl(schema, object_name, object_type)}


@app.get("/objects/dependents", dependencies=[Depends(viewer)])
def api_dependents(schema: str, object_name: str):
    return object_manager.dependent_objects(schema, object_name)


class DropObjectRequest(BaseModel):
    schema_name: str
    object_name: str
    object_type: str
    confirm: bool = False


@app.post("/objects/drop")
def api_drop_object(req: DropObjectRequest, username: str = Depends(admin)):
    try:
        object_manager.drop_object(req.schema_name, req.object_name, req.object_type, req.confirm)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    log.warning("DROP %s %s.%s bởi %s", req.object_type, req.schema_name, req.object_name, username)
    return {"status": "dropped"}


# ===================================================================
# Mục 3 — Automation Designer
# ===================================================================

class CreateJobRequest(BaseModel):
    name: str
    targets: list[str]
    steps: list[dict]
    schedule_cron: str | None = None


# Job chứa SQL tuỳ ý chạy trên các target -> cần admin trên TỪNG target
@app.post("/automation/jobs")
def api_create_job(req: CreateJobRequest, username: str = Depends(current_user)):
    for target in req.targets:
        ensure_role(username, target, "admin")
    job_id = automation_designer.create_job(req.name, req.targets, req.steps, req.schedule_cron)
    log.warning("Automation job %s (%s) tạo bởi %s", job_id, req.name, username)
    return {"job_id": job_id}


@app.get("/automation/jobs", dependencies=[Depends(viewer)])
def api_list_jobs():
    return automation_designer.list_jobs()


@app.post("/automation/jobs/{job_id}/run")
def api_run_job(job_id: int, username: str = Depends(current_user)):
    try:
        job = automation_designer._get_job(job_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    for target in job["targets"]:
        ensure_role(username, target, "operator")
    log.warning("Automation job %s chạy thủ công bởi %s", job_id, username)
    return automation_designer.run_job(job_id)


@app.get("/automation/jobs/{job_id}/history", dependencies=[Depends(viewer)])
def api_job_history(job_id: int):
    return automation_designer.job_history(job_id)


# ===================================================================
# Mục 3/6 — Connection registry (đa CSDL/máy chủ)
# ===================================================================

class RegisterConnectionRequest(BaseModel):
    name: str
    dsn: str
    username: str
    env: str = "uat"
    note: str = ""


@app.post("/connections")
def api_register_connection(req: RegisterConnectionRequest, username: str = Depends(admin)):
    if req.name == PRIMARY_CONNECTION_NAME:
        raise HTTPException(status_code=400, detail="Không được ghi đè kết nối chính qua API")
    conn_registry.register_connection(req.name, req.dsn, req.username, req.env, req.note)
    log.warning("Kết nối '%s' (%s) đăng ký bởi %s", req.name, req.dsn, username)
    return {"status": "registered"}


@app.get("/connections", dependencies=[Depends(viewer)])
def api_list_connections():
    return conn_registry.list_connections()


# ===================================================================
# Mục 4 — Schema/Data Compare (kiểm tra quyền trên từng target)
# ===================================================================

@app.get("/compare/schema")
def api_compare_schema(target_a: str, target_b: str, schema: str, username: str = Depends(current_user)):
    ensure_role(username, target_a, "viewer")
    ensure_role(username, target_b, "viewer")
    return schema_compare.compare_schema_live(target_a, target_b, schema)


@app.post("/compare/snapshot")
def api_create_snapshot(target: str, schema: str, snapshot_name: str, username: str = Depends(current_user)):
    ensure_role(username, target, "operator")
    snap_id = schema_compare.create_snapshot(target, schema, snapshot_name)
    return {"snapshot_id": snap_id}


@app.get("/compare/with-snapshot")
def api_compare_with_snapshot(target: str, schema: str, snapshot_name: str,
                              username: str = Depends(current_user)):
    ensure_role(username, target, "viewer")
    try:
        return schema_compare.compare_with_snapshot(target, schema, snapshot_name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/compare/data")
def api_compare_data(target_a: str, target_b: str, schema: str, table: str, pk_column: str,
                     username: str = Depends(current_user)):
    ensure_role(username, target_a, "viewer")
    ensure_role(username, target_b, "viewer")
    return schema_compare.compare_table_data(target_a, target_b, schema, table, pk_column)


# ===================================================================
# Mục 5 — Health Check + dự báo dung lượng
# ===================================================================

@app.get("/healthcheck/run", dependencies=[Depends(viewer)])
def api_run_healthcheck():
    results = health_check.run_all_checks()
    return {"summary": health_check.summary(results), "checks": results}


@app.get("/capacity/forecast", dependencies=[Depends(viewer)])
def api_capacity_forecast(tablespace: str):
    return health_check.forecast_tablespace_full(tablespace)


# ===================================================================
# Mục 6 — Session Manager + RBAC
# ===================================================================

@app.get("/sessions", dependencies=[Depends(viewer)])
def api_list_sessions():
    return session_manager.list_sessions_with_locks()


@app.get("/sessions/blocking-tree", dependencies=[Depends(viewer)])
def api_blocking_tree():
    return session_manager.blocking_tree()


class KillSessionRequest(BaseModel):
    sid: int
    serial: int
    reason: str
    immediate: bool = True
    # `actor` không còn nhận từ client — lấy từ user đã xác thực để audit không bị giả mạo


@app.post("/sessions/kill")
def api_kill_session(req: KillSessionRequest, username: str = Depends(operator)):
    try:
        session_manager.kill_session(req.sid, req.serial, username, req.reason, req.immediate)
        return {"status": "killed"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/sessions/kill-audit", dependencies=[Depends(operator)])
def api_kill_audit():
    return session_manager.kill_audit_history()


class GrantPermissionRequest(BaseModel):
    username: str
    connection_name: str
    role: str


@app.post("/rbac/grant")
def api_grant_permission(req: GrantPermissionRequest, actor: str = Depends(admin)):
    try:
        session_manager.grant_permission(req.username, req.connection_name, req.role)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="User hoặc kết nối chưa tồn tại")
    log.warning("RBAC: %s cấp '%s' cho %s trên %s", actor, req.role, req.username, req.connection_name)
    return {"status": "granted"}


@app.get("/rbac/permissions")
def api_list_permissions(username: str, actor: str = Depends(current_user)):
    # Ai cũng xem được quyền của chính mình; xem của người khác cần admin
    if username != actor:
        ensure_role(actor, PRIMARY_CONNECTION_NAME, "admin")
    return session_manager.list_permissions(username)
