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
# Tắt out-of-band break của driver thin. Cần bật (=1) khi đường mạng không hỗ trợ TCP urgent
# data, ví dụ cổng chuyển tiếp của QEMU user-mode networking; nếu không, kết nối bị cắt ngay
# sau bước bắt tay với lỗi DPY-4011.
ORACLE_DISABLE_OOB = os.environ.get("ORACLE_DISABLE_OOB", "0").lower() in ("1", "true", "yes")

# --- SQLite (time-series store + metadata, tạm thay Postgres) ---
# File cục bộ, tự tạo khi chạy lần đầu — không cần cài đặt DB server riêng.
SQLITE_PATH = os.environ.get("MONITOR_SQLITE_PATH", "monitor.db")

# --- Xác thực / phân quyền API (xem auth.py) ---
# Tên kết nối đại diện cho CSDL chính ở trên trong bảng connections/rbac_permissions.
PRIMARY_CONNECTION_NAME = os.environ.get("PRIMARY_CONNECTION_NAME", "primary")
# Danh sách origin được phép gọi API từ trình duyệt, phân tách bằng dấu phẩy.
# Mặc định "*" để tiện test — đặt domain cụ thể khi triển khai thật.
CORS_ORIGINS = [o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o.strip()]

# --- Thông số thu thập ---
POLL_INTERVAL_SECONDS = int(os.environ.get("POLL_INTERVAL_SECONDS", 15))
RETENTION_DAYS = int(os.environ.get("RETENTION_DAYS", 30))
