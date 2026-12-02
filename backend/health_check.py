"""
Mục 5: Kiểm tra sức khỏe CSDL (Health Check) + quản lý/dự báo dung lượng.

Kiến trúc rule-based mở rộng được: mỗi check là 1 hàm trả về (status, message, detail).
Bản skeleton này có ~22 check khởi điểm trải đều Performance/Configuration/Security/
Storage — để đạt yêu cầu "tối thiểu 200 hạng mục" cần bổ sung thêm theo cùng khuôn mẫu
(xem CHECKS ở cuối file, thêm entry mới là đủ, không cần sửa engine).
"""
import db_oracle

CheckResult = dict  # {"id","category","title","status","message"}


# ---------------------------------------------------------------
# Performance
# ---------------------------------------------------------------

def check_buffer_cache_hit_ratio():
    rows = db_oracle._fetch_all("""
        SELECT ROUND((1 - (phy.value / (cur.value + con.value))) * 100, 2) AS hit_ratio
        FROM v$sysstat phy, v$sysstat cur, v$sysstat con
        WHERE phy.name='physical reads' AND cur.name='db block gets' AND con.name='consistent gets'
    """)
    ratio = rows[0]["hit_ratio"] if rows else None
    status = "ok" if ratio and ratio >= 90 else "warn" if ratio and ratio >= 80 else "crit"
    return {"category": "Performance", "title": "Buffer cache hit ratio", "status": status,
            "message": f"{ratio}%" if ratio is not None else "Không lấy được dữ liệu"}


def check_library_cache_hit_ratio():
    rows = db_oracle._fetch_all("""
        SELECT ROUND(SUM(pinhits)/NULLIF(SUM(pins),0)*100, 2) AS hit_ratio FROM v$librarycache
    """)
    ratio = rows[0]["hit_ratio"] if rows else None
    status = "ok" if ratio and ratio >= 95 else "warn" if ratio and ratio >= 90 else "crit"
    return {"category": "Performance", "title": "Library cache hit ratio", "status": status,
            "message": f"{ratio}%" if ratio is not None else "Không lấy được dữ liệu"}


def check_long_running_sessions():
    rows = db_oracle._fetch_all("""
        SELECT COUNT(*) AS c FROM v$session
        WHERE status='ACTIVE' AND type='USER' AND last_call_et > 1800
    """)
    c = rows[0]["c"] if rows else 0
    status = "ok" if c == 0 else "warn" if c < 5 else "crit"
    return {"category": "Performance", "title": "Session chạy liên tục > 30 phút", "status": status,
            "message": f"{c} session"}


def check_top_wait_class_other():
    rows = db_oracle._fetch_all("""
        SELECT ROUND(time_waited/NULLIF((SELECT SUM(time_waited) FROM v$system_event),0)*100,1) AS pct
        FROM v$system_event WHERE wait_class = 'Other'
    """)
    pct = rows[0]["pct"] if rows else 0
    status = "ok" if pct < 10 else "warn" if pct < 25 else "crit"
    return {"category": "Performance", "title": "Tỷ lệ wait_class 'Other'", "status": status, "message": f"{pct}%"}


# ---------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------

def check_sga_pga_autotune():
    rows = db_oracle._fetch_all("SELECT value FROM v$parameter WHERE name='memory_target'")
    auto = rows and rows[0]["value"] not in (None, "0")
    return {"category": "Configuration", "title": "Memory auto-tuning (memory_target)",
            "status": "ok" if auto else "warn",
            "message": "Đang bật" if auto else "Chưa bật — nên xem xét bật hoặc tự quản lý SGA/PGA rõ ràng"}


def check_processes_utilization():
    rows = db_oracle._fetch_all("""
        SELECT ROUND(current_utilization/NULLIF(limit_value,0)*100,1) AS pct
        FROM v$resource_limit WHERE resource_name='processes'
    """)
    pct = rows[0]["pct"] if rows else 0
    status = "ok" if pct < 70 else "warn" if pct < 90 else "crit"
    return {"category": "Configuration", "title": "Sử dụng giới hạn processes", "status": status, "message": f"{pct}%"}


def check_archivelog_mode():
    rows = db_oracle._fetch_all("SELECT log_mode FROM v$database")
    mode = rows[0]["log_mode"] if rows else "UNKNOWN"
    return {"category": "Configuration", "title": "Archive log mode",
            "status": "ok" if mode == "ARCHIVELOG" else "warn", "message": mode}


def check_invalid_objects():
    rows = db_oracle._fetch_all("SELECT COUNT(*) AS c FROM dba_objects WHERE status != 'VALID'")
    c = rows[0]["c"] if rows else 0
    status = "ok" if c == 0 else "warn" if c < 10 else "crit"
    return {"category": "Configuration", "title": "Object ở trạng thái INVALID", "status": status, "message": f"{c} object"}


# ---------------------------------------------------------------
# Security
# ---------------------------------------------------------------

def check_default_passwords():
    rows = db_oracle._fetch_all("SELECT COUNT(*) AS c FROM dba_users_with_defpwd")
    c = rows[0]["c"] if rows else 0
    return {"category": "Security", "title": "User còn dùng mật khẩu mặc định",
            "status": "ok" if c == 0 else "crit", "message": f"{c} user"}


def check_audit_enabled():
    rows = db_oracle._fetch_all("SELECT value FROM v$parameter WHERE name='audit_trail'")
    val = rows[0]["value"] if rows else None
    enabled = val not in (None, "NONE")
    return {"category": "Security", "title": "Audit trail", "status": "ok" if enabled else "warn",
            "message": val or "NONE"}


def check_expired_accounts():
    rows = db_oracle._fetch_all("""
        SELECT COUNT(*) AS c FROM dba_users WHERE account_status LIKE '%EXPIRED%'
    """)
    c = rows[0]["c"] if rows else 0
    return {"category": "Security", "title": "Tài khoản hết hạn mật khẩu", "status": "ok" if c == 0 else "warn",
            "message": f"{c} tài khoản"}


def check_public_grants_sensitive():
    rows = db_oracle._fetch_all("""
        SELECT COUNT(*) AS c FROM dba_tab_privs
        WHERE grantee = 'PUBLIC' AND table_name IN ('ALL_SOURCE','DBA_USERS','DBA_ROLE_PRIVS')
    """)
    c = rows[0]["c"] if rows else 0
    return {"category": "Security", "title": "PUBLIC có quyền trên dictionary nhạy cảm",
            "status": "ok" if c == 0 else "warn", "message": f"{c} grant"}


# ---------------------------------------------------------------
# Storage / dung lượng
# ---------------------------------------------------------------

def check_tablespace_usage():
    rows = db_oracle._fetch_all("""
        SELECT tablespace_name, ROUND(used_percent,1) AS used_pct
        FROM dba_tablespace_usage_metrics ORDER BY used_percent DESC
    """)
    worst = rows[0] if rows else None
    if not worst:
        return {"category": "Storage", "title": "Tablespace usage", "status": "ok", "message": "Không có dữ liệu"}
    status = "ok" if worst["used_pct"] < 80 else "warn" if worst["used_pct"] < 90 else "crit"
    return {"category": "Storage", "title": "Tablespace đầy nhất",
            "status": status, "message": f"{worst['tablespace_name']}: {worst['used_pct']}%"}


def check_datafile_autoextend_maxed():
    rows = db_oracle._fetch_all("""
        SELECT COUNT(*) AS c FROM dba_data_files
        WHERE autoextensible='YES' AND bytes >= maxbytes AND maxbytes > 0
    """)
    c = rows[0]["c"] if rows else 0
    return {"category": "Storage", "title": "Datafile đã chạm giới hạn autoextend",
            "status": "ok" if c == 0 else "crit", "message": f"{c} datafile"}


def check_flash_recovery_area_usage():
    rows = db_oracle._fetch_all("""
        SELECT ROUND(space_used/NULLIF(space_limit,0)*100,1) AS pct FROM v$recovery_file_dest
    """)
    pct = rows[0]["pct"] if rows else None
    status = "ok" if pct is None or pct < 80 else "warn" if pct < 95 else "crit"
    return {"category": "Storage", "title": "FRA (Flash Recovery Area) usage", "status": status,
            "message": f"{pct}%" if pct is not None else "Không cấu hình FRA"}


# Danh mục check: thêm entry mới vào đây để tăng dần tới 200 (không cần sửa engine)
CHECKS = [
    check_buffer_cache_hit_ratio, check_library_cache_hit_ratio,
    check_long_running_sessions, check_top_wait_class_other,
    check_sga_pga_autotune, check_processes_utilization,
    check_archivelog_mode, check_invalid_objects,
    check_default_passwords, check_audit_enabled,
    check_expired_accounts, check_public_grants_sensitive,
    check_tablespace_usage, check_datafile_autoextend_maxed,
    check_flash_recovery_area_usage,
]


def run_all_checks() -> list[CheckResult]:
    results = []
    for check_fn in CHECKS:
        try:
            results.append(check_fn())
        except Exception as e:
            results.append({"category": "Unknown", "title": check_fn.__name__, "status": "error", "message": str(e)})
    return results


def summary(results: list[CheckResult]) -> dict:
    counts = {"ok": 0, "warn": 0, "crit": 0, "error": 0}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"total": len(results), **counts}


# ---------------------------------------------------------------
# Dự báo dung lượng (capacity forecasting) — dựa trên lịch sử tự lưu
# (Oracle không giữ sẵn lịch sử dung lượng nếu không có AWR)
# ---------------------------------------------------------------

def record_tablespace_usage_snapshot():
    """Gọi định kỳ (ví dụ 1 lần/ngày qua scheduler) để tích lũy lịch sử dự báo."""
    import db_timeseries as ts
    rows = db_oracle._fetch_all("""
        SELECT tablespace_name, used_space * 8192 AS used_bytes, tablespace_size * 8192 AS total_bytes
        FROM dba_tablespace_usage_metrics
    """)
    for r in rows:
        ts.write_metric("tablespace_used_bytes", r["used_bytes"], tags={"tablespace": r["tablespace_name"]})


def forecast_tablespace_full(tablespace: str, days_history: int = 30) -> dict:
    """Hồi quy tuyến tính đơn giản trên lịch sử đã tự lưu để ước tính ngày đầy."""
    import db_timeseries as ts
    from datetime import datetime, timedelta
    now = datetime.utcnow()
    rows = ts.read_metric_range("tablespace_used_bytes", now - timedelta(days=days_history), now)
    rows = [r for r in rows if r.get("tags", {}).get("tablespace") == tablespace]
    if len(rows) < 2:
        return {"tablespace": tablespace, "forecast": None, "message": "Chưa đủ lịch sử để dự báo"}

    xs = [(r["ts"] - rows[0]["ts"]).total_seconds() for r in rows]
    ys = [r["value"] for r in rows]
    n = len(xs)
    mean_x, mean_y = sum(xs) / n, sum(ys) / n
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / max(sum((x - mean_x) ** 2 for x in xs), 1e-9)

    if slope <= 0:
        return {"tablespace": tablespace, "forecast": None, "message": "Dung lượng không tăng, chưa có rủi ro"}

    total_rows = db_oracle._fetch_all(
        "SELECT tablespace_size*8192 AS total_bytes FROM dba_tablespace_usage_metrics WHERE tablespace_name=:t",
        {"t": tablespace})
    total_bytes = total_rows[0]["total_bytes"] if total_rows else None
    if not total_bytes:
        return {"tablespace": tablespace, "forecast": None, "message": "Không lấy được dung lượng tối đa"}

    seconds_to_full = (total_bytes - ys[-1]) / slope
    eta = now + timedelta(seconds=max(seconds_to_full, 0))
    return {"tablespace": tablespace, "forecast": eta.isoformat(),
            "growth_bytes_per_day": round(slope * 86400, 2)}
