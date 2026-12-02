"""
Data collector: polling định kỳ Oracle, tự tính delta cho các counter tích lũy
(v$sysstat, v$system_event), ghi kết quả vào Postgres time-series store.
Chạy nền bằng APScheduler, khởi động cùng FastAPI app (xem main.py).
"""
import logging
import time
from datetime import datetime

import db_oracle
import db_timeseries as ts
from config import POLL_INTERVAL_SECONDS

log = logging.getLogger("oracle_monitor.collector")

# Giữ snapshot lần poll trước để tự tính delta (Oracle trả về số TÍCH LŨY)
_last_sysstat: dict = {}
_last_wait_events: dict = {}
_last_poll_time: float | None = None

# Ngưỡng cảnh báo (ms) — có thể đưa ra config/UI sau này thay vì hardcode
WAIT_THRESHOLDS_MS = {
    "log file sync": 30,
    "db file sequential read": 35,
    "db file scattered read": 25,
    "buffer busy waits": 20,
}


def poll_once():
    """1 chu kỳ thu thập — gọi bởi scheduler mỗi POLL_INTERVAL_SECONDS giây."""
    global _last_sysstat, _last_wait_events, _last_poll_time
    now = time.monotonic()
    elapsed = (now - _last_poll_time) if _last_poll_time else POLL_INTERVAL_SECONDS
    _last_poll_time = now

    try:
        _collect_iostat()
        _collect_sysstat_delta(elapsed)
        _collect_sessions()
        _collect_wait_events_delta(elapsed)
    except Exception:
        log.exception("Lỗi khi poll Oracle — bỏ qua chu kỳ này, thử lại lần sau")


def _collect_iostat():
    io = db_oracle.get_iostat_summary()
    if not io:
        return
    ts.write_metrics_batch([
        ("iops_read", io.get("total_reads") or 0, None),
        ("iops_write", io.get("total_writes") or 0, None),
        ("io_read_mb", io.get("read_mb") or 0, None),
        ("io_write_mb", io.get("write_mb") or 0, None),
    ])


def _collect_sysstat_delta(elapsed_sec: float):
    """physical reads/writes là counter tích lũy -> delta / thời gian = rate."""
    global _last_sysstat
    current = db_oracle.get_sysstat_counters()
    if _last_sysstat and elapsed_sec > 0:
        for name, value in current.items():
            prev = _last_sysstat.get(name)
            if prev is not None and value >= prev:
                rate = (value - prev) / elapsed_sec
                metric_name = "sysstat_" + name.replace(" ", "_")
                ts.write_metric(metric_name, rate)
    _last_sysstat = current


def _collect_sessions():
    count = db_oracle.get_active_session_count()
    ts.write_metric("active_sessions", count)

    # Ghi kèm phân bố theo program để tái hiện lại "sơ đồ dòng chảy"
    rows = db_oracle.get_session_flow()
    by_wait_class: dict[str, int] = {}
    for r in rows:
        wc = r.get("wait_class") or "NONE"
        by_wait_class[wc] = by_wait_class.get(wc, 0) + 1
    for wc, cnt in by_wait_class.items():
        ts.write_metric("sessions_by_wait_class", cnt, tags={"wait_class": wc})


def _collect_wait_events_delta(elapsed_sec: float):
    """v$system_event tích lũy từ startup -> tự trừ để ra ms chờ / giây."""
    global _last_wait_events
    current_rows = db_oracle.get_wait_events_cumulative()
    current = {r["event"]: r for r in current_rows}

    if _last_wait_events and elapsed_sec > 0:
        for event, row in current.items():
            prev = _last_wait_events.get(event)
            if prev is None:
                continue
            delta_time_cs = row["time_waited"] - prev["time_waited"]  # centiseconds
            if delta_time_cs < 0:
                continue  # instance vừa restart, counter reset — bỏ qua chu kỳ này
            delta_waits = max(row["total_waits"] - prev["total_waits"], 1)
            avg_wait_ms = (delta_time_cs * 10) / delta_waits  # cs -> ms

            ts.write_metric("wait_event_ms", round(avg_wait_ms, 2),
                             tags={"event": event, "wait_class": row["wait_class"]})

            threshold = WAIT_THRESHOLDS_MS.get(event)
            if threshold and avg_wait_ms >= threshold:
                ts.write_incident(
                    severity="warn" if avg_wait_ms < threshold * 2 else "crit",
                    title=f"Wait event vượt ngưỡng: {event}",
                    detail=f"{avg_wait_ms:.1f} ms (ngưỡng {threshold} ms)",
                )
                log.warning("Bottleneck: %s = %.1f ms (ngưỡng %s ms)", event, avg_wait_ms, threshold)

    _last_wait_events = current


def start_scheduler():
    from apscheduler.schedulers.background import BackgroundScheduler
    sched = BackgroundScheduler()
    sched.add_job(poll_once, "interval", seconds=POLL_INTERVAL_SECONDS,
                  id="oracle_poll", max_instances=1, coalesce=True)
    sched.start()
    log.info("Collector scheduler started, interval=%ss", POLL_INTERVAL_SECONDS)
    return sched
