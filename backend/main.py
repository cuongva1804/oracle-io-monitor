"""
API layer: REST + WebSocket cho frontend dashboard (thay cho dữ liệu mock trong artifact demo).
Chạy: uvicorn main:app --host 0.0.0.0 --port 8080
"""
import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

import db_oracle
import db_timeseries as ts
import collector

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("oracle_monitor.api")

_scheduler = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _scheduler
    db_oracle.init_pool()
    _scheduler = collector.start_scheduler()
    yield
    if _scheduler:
        _scheduler.shutdown()


app = FastAPI(title="Oracle I/O Monitor API", lifespan=lifespan)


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
