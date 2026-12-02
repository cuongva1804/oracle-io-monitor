"""
Cấu hình đọc từ biến môi trường (.env). Không hardcode mật khẩu trong code.
"""
import os
from dotenv import load_dotenv

load_dotenv()

# --- Oracle (nguồn dữ liệu, user chỉ đọc monitor_ro) ---
ORACLE_USER = os.environ["ORACLE_MONITOR_USER"]          # ví dụ: monitor_ro
ORACLE_PASSWORD = os.environ["ORACLE_MONITOR_PASSWORD"]
ORACLE_DSN = os.environ["ORACLE_MONITOR_DSN"]             # ví dụ: host:1521/cdbims hoặc PDB service name
ORACLE_POOL_MIN = int(os.environ.get("ORACLE_POOL_MIN", 1))
ORACLE_POOL_MAX = int(os.environ.get("ORACLE_POOL_MAX", 4))

# --- Postgres (time-series store, tái dùng hạ tầng sẵn có) ---
PG_DSN = os.environ["MONITOR_PG_DSN"]                     # ví dụ: postgresql://user:pass@host:5432/bvcmp_uat

# --- Thông số thu thập ---
POLL_INTERVAL_SECONDS = int(os.environ.get("POLL_INTERVAL_SECONDS", 15))
RETENTION_DAYS = int(os.environ.get("RETENTION_DAYS", 30))
