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
from datetime import datetime

import connections
import db_timeseries as ts
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

log = logging.getLogger("oracle_monitor.automation")

_scheduler: BackgroundScheduler | None = None


def init_scheduler(scheduler: BackgroundScheduler):
    global _scheduler
    _scheduler = scheduler


def create_job(name: str, targets: list[str], steps: list[dict], schedule_cron: str | None = None) -> int:
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO monitor.automation_jobs (name, targets, steps, schedule_cron) "
            "VALUES (%s,%s,%s,%s) RETURNING id",
            (name, json.dumps(targets), json.dumps(steps), schedule_cron),
        )
        job_id = cur.fetchone()[0]

    if schedule_cron and _scheduler:
        _scheduler.add_job(
            run_job, CronTrigger.from_crontab(schedule_cron),
            args=[job_id], id=f"job_{job_id}", replace_existing=True,
        )
    return job_id


def list_jobs() -> list[dict]:
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute("SELECT id, name, targets, steps, schedule_cron, created_at FROM monitor.automation_jobs ORDER BY id DESC")
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def _get_job(job_id: int) -> dict:
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute("SELECT name, targets, steps FROM monitor.automation_jobs WHERE id=%s", (job_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError(f"Job {job_id} không tồn tại")
        return {"name": row[0], "targets": row[1], "steps": row[2]}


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
    conn = ts.get_conn()
    overall_status = "ok" if all(r["status"] == "ok" for r in results) else "error"
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO monitor.automation_job_runs (job_id, status, results, run_at) "
            "VALUES (%s,%s,%s,%s)",
            (job_id, overall_status, json.dumps(results), datetime.utcnow()),
        )


def job_history(job_id: int, limit: int = 20) -> list[dict]:
    conn = ts.get_conn()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT run_at, status, results FROM monitor.automation_job_runs "
            "WHERE job_id=%s ORDER BY run_at DESC LIMIT %s",
            (job_id, limit),
        )
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]
