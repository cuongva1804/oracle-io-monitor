"""
API layer: REST + WebSocket cho frontend dashboard (thay cho dữ liệu mock trong artifact demo).
Chạy: uvicorn main:app --host 0.0.0.0 --port 8080
"""
import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import db_oracle
import db_store as ts
import collector
import object_manager
import automation_designer
import schema_compare
import health_check
import session_manager
import connections as conn_registry

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("oracle_monitor.api")

_scheduler = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _scheduler
    ts.init_db()  # tự tạo file SQLite + toàn bộ bảng nếu chưa có, không cần chạy schema.sql tay
    db_oracle.init_pool()
    _scheduler = collector.start_scheduler()
    automation_designer.init_scheduler(_scheduler)  # dùng chung scheduler cho automation jobs
    yield
    if _scheduler:
        _scheduler.shutdown()


app = FastAPI(title="Oracle I/O Monitor API", lifespan=lifespan)

# Cho phép frontend (file tĩnh, có thể mở từ origin khác) gọi API.
# Thu hẹp allow_origins về domain thật trước khi đưa lên production.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------
# REST — snapshot hiện tại (panel KPI + Bottleneck)
# ---------------------------------------------------------------

@app.get("/metrics/live")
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

@app.get("/flow")
def flow():
    return db_oracle.get_session_flow()


# ---------------------------------------------------------------
# REST — replay lịch sử
# ---------------------------------------------------------------

@app.get("/replay")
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


@app.post("/analyze/rewrite")
def analyze_rewrite(req: RewriteRequest):
    results = []
    for i, c in enumerate(req.candidates):
        cost = db_oracle.explain_cost(c.sql_text, statement_id=f"rw_{i}")
        results.append({"title": c.title, "sql_text": c.sql_text, "cost": cost})
    results.sort(key=lambda r: (r["cost"] is None, r["cost"]))
    return {"best": results[0] if results else None, "all": results}


# ---------------------------------------------------------------
# REST — SQL capture real-time (panel Index Analyzer, dùng cho frontend demo)
# ---------------------------------------------------------------

@app.get("/sql/top-active")
def api_top_sql(limit: int = 20):
    return db_oracle.get_top_sql(limit)


class IndexWhatifRequest(BaseModel):
    sql_before: str
    create_index_ddl: str
    sql_after_with_hint: str
    drop_index_ddl: str


@app.post("/analyze/index-whatif")
def api_index_whatif(req: IndexWhatifRequest):
    return db_oracle.whatif_index(
        req.sql_before, req.create_index_ddl, req.sql_after_with_hint, req.drop_index_ddl
    )


# ---------------------------------------------------------------
# WebSocket — đẩy số liệu live cho dashboard (thay setInterval giả lập)
# ---------------------------------------------------------------

@app.websocket("/ws/live")
async def ws_live(websocket: WebSocket):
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

@app.get("/objects")
def api_list_objects(schema: str, object_type: str | None = None):
    return object_manager.list_objects(schema, object_type)


@app.get("/objects/ddl")
def api_get_ddl(schema: str, object_name: str, object_type: str):
    return {"ddl": object_manager.get_ddl(schema, object_name, object_type)}


@app.get("/objects/dependents")
def api_dependents(schema: str, object_name: str):
    return object_manager.dependent_objects(schema, object_name)


class DropObjectRequest(BaseModel):
    schema_name: str
    object_name: str
    object_type: str
    confirm: bool = False


@app.post("/objects/drop")
def api_drop_object(req: DropObjectRequest):
    try:
        object_manager.drop_object(req.schema_name, req.object_name, req.object_type, req.confirm)
        return {"status": "dropped"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ===================================================================
# Mục 3 — Automation Designer
# ===================================================================

class CreateJobRequest(BaseModel):
    name: str
    targets: list[str]
    steps: list[dict]
    schedule_cron: str | None = None


@app.post("/automation/jobs")
def api_create_job(req: CreateJobRequest):
    job_id = automation_designer.create_job(req.name, req.targets, req.steps, req.schedule_cron)
    return {"job_id": job_id}


@app.get("/automation/jobs")
def api_list_jobs():
    return automation_designer.list_jobs()


@app.post("/automation/jobs/{job_id}/run")
def api_run_job(job_id: int):
    return automation_designer.run_job(job_id)


@app.get("/automation/jobs/{job_id}/history")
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
def api_register_connection(req: RegisterConnectionRequest):
    conn_registry.register_connection(req.name, req.dsn, req.username, req.env, req.note)
    return {"status": "registered"}


@app.get("/connections")
def api_list_connections():
    return conn_registry.list_connections()


# ===================================================================
# Mục 4 — Schema/Data Compare
# ===================================================================

@app.get("/compare/schema")
def api_compare_schema(target_a: str, target_b: str, schema: str):
    return schema_compare.compare_schema_live(target_a, target_b, schema)


@app.post("/compare/snapshot")
def api_create_snapshot(target: str, schema: str, snapshot_name: str):
    snap_id = schema_compare.create_snapshot(target, schema, snapshot_name)
    return {"snapshot_id": snap_id}


@app.get("/compare/with-snapshot")
def api_compare_with_snapshot(target: str, schema: str, snapshot_name: str):
    try:
        return schema_compare.compare_with_snapshot(target, schema, snapshot_name)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/compare/data")
def api_compare_data(target_a: str, target_b: str, schema: str, table: str, pk_column: str):
    return schema_compare.compare_table_data(target_a, target_b, schema, table, pk_column)


# ===================================================================
# Mục 5 — Health Check + dự báo dung lượng
# ===================================================================

@app.get("/healthcheck/run")
def api_run_healthcheck():
    results = health_check.run_all_checks()
    return {"summary": health_check.summary(results), "checks": results}


@app.get("/capacity/forecast")
def api_capacity_forecast(tablespace: str):
    return health_check.forecast_tablespace_full(tablespace)


# ===================================================================
# Mục 6 — Session Manager + RBAC
# ===================================================================

@app.get("/sessions")
def api_list_sessions():
    return session_manager.list_sessions_with_locks()


@app.get("/sessions/blocking-tree")
def api_blocking_tree():
    return session_manager.blocking_tree()


class KillSessionRequest(BaseModel):
    sid: int
    serial: int
    actor: str
    reason: str
    immediate: bool = True


@app.post("/sessions/kill")
def api_kill_session(req: KillSessionRequest):
    try:
        session_manager.kill_session(req.sid, req.serial, req.actor, req.reason, req.immediate)
        return {"status": "killed"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/sessions/kill-audit")
def api_kill_audit():
    return session_manager.kill_audit_history()


class GrantPermissionRequest(BaseModel):
    username: str
    connection_name: str
    role: str


@app.post("/rbac/grant")
def api_grant_permission(req: GrantPermissionRequest):
    try:
        session_manager.grant_permission(req.username, req.connection_name, req.role)
        return {"status": "granted"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/rbac/permissions")
def api_list_permissions(username: str):
    return session_manager.list_permissions(username)
