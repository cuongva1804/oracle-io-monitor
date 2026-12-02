"""
Mục 3 (phần Automation Designer): thiết kế tác vụ tự động, lập lịch và thực thi
trên một hoặc nhiều CSDL cùng lúc.

Đây là PHẦN BACKEND (engine thực thi job). Phần "kéo-thả" là việc của frontend —
frontend gọi API dưới đây để lưu job dưới dạng danh sách bước (steps) kiểu JSON,
backend chỉ cần chạy tuần tự, không quan tâm giao diện kéo-thả được build thế nào.

Job định nghĩa dạng:
{
  "name": "...",
  "targets": ["cdbims_prod", "cdbims_uat"],   # chạy trên nhiều CSDL cùng lúc
  "schedule": "cron: 0 2 * * *",              # hoặc None để chạy thủ công
  "steps": [
     {"type": "sql", "sql": "..."},
     {"type": "plsql", "sql": "BEGIN ... END;"}
  ]
}
"""
import json
import logging
from datetime import datetime, timezone

import connections
import db_store as ts
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

log = logging.getLogger("oracle_monitor.automation")

_scheduler: BackgroundScheduler | None = None


def init_scheduler(scheduler: BackgroundScheduler):
    global _scheduler
    _scheduler = scheduler


def create_job(name: str, targets: list[str], steps: list[dict], schedule_cron: str | None = None) -> int:
    now = datetime.now(timezone.utc).isoformat()
    with ts.get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO automation_jobs (name, targets, steps, schedule_cron, created_at) VALUES (?,?,?,?,?)",
            (name, json.dumps(targets), json.dumps(steps), schedule_cron, now),
        )
        job_id = cur.lastrowid

    if schedule_cron and _scheduler:
        _scheduler.add_job(
            run_job, CronTrigger.from_crontab(schedule_cron),
            args=[job_id], id=f"job_{job_id}", replace_existing=True,
        )
    return job_id


def list_jobs() -> list[dict]:
    with ts.get_conn() as conn:
        cur = conn.execute("SELECT id, name, targets, steps, schedule_cron, created_at FROM automation_jobs ORDER BY id DESC")
        rows = []
        for r in cur.fetchall():
            d = dict(r)
            d["targets"] = json.loads(d["targets"])
            d["steps"] = json.loads(d["steps"])
            rows.append(d)
        return rows


def _get_job(job_id: int) -> dict:
    with ts.get_conn() as conn:
        cur = conn.execute("SELECT name, targets, steps FROM automation_jobs WHERE id=?", (job_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError(f"Job {job_id} không tồn tại")
        return {"name": row["name"], "targets": json.loads(row["targets"]), "steps": json.loads(row["steps"])}


def run_job(job_id: int) -> dict:
    """Chạy job: tuần tự từng step, trên từng target. Ghi lại kết quả mỗi target."""
    job = _get_job(job_id)
    results = []
    for target in job["targets"]:
        target_result = {"target": target, "steps": [], "status": "ok"}
        for step in job["steps"]:
            try:
                rows = connections.run_query(target, step["sql"])
                target_result["steps"].append({"sql": step["sql"][:200], "status": "ok", "rows": len(rows)})
            except Exception as e:
                target_result["steps"].append({"sql": step["sql"][:200], "status": "error", "error": str(e)})
                target_result["status"] = "error"
                log.error("Job %s lỗi tại target %s: %s", job_id, target, e)
                break  # dừng job cho target này nếu 1 step lỗi
        results.append(target_result)

    _record_run(job_id, results)
    return {"job_id": job_id, "job_name": job["name"], "results": results}


def _record_run(job_id: int, results: list[dict]):
    overall_status = "ok" if all(r["status"] == "ok" for r in results) else "error"
    with ts.get_conn() as conn:
        conn.execute(
            "INSERT INTO automation_job_runs (job_id, status, results, run_at) VALUES (?,?,?,?)",
            (job_id, overall_status, json.dumps(results), datetime.now(timezone.utc).isoformat()),
        )


def job_history(job_id: int, limit: int = 20) -> list[dict]:
    with ts.get_conn() as conn:
        cur = conn.execute(
            "SELECT run_at, status, results FROM automation_job_runs "
            "WHERE job_id=? ORDER BY run_at DESC LIMIT ?",
            (job_id, limit),
        )
        rows = []
        for r in cur.fetchall():
            d = dict(r)
            d["results"] = json.loads(d["results"])
            rows.append(d)
        return rows
