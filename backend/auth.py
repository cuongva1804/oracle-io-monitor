"""
Xác thực API bằng Bearer token + phân quyền theo RBAC sẵn có (session_manager.rbac_*).

- Mỗi user của công cụ (bảng rbac_users) có thể có nhiều API token. Token chỉ hiển thị
  1 lần lúc tạo; DB chỉ lưu SHA-256 của token nên lộ file monitor.db cũng không lộ token.
- Client gửi header:  Authorization: Bearer <token>
  (WebSocket /ws/live không gửi được header từ trình duyệt -> dùng ?token=<token>).
- Phân quyền: mỗi endpoint yêu cầu role tối thiểu (viewer < operator < admin) trên 1 kết
  nối. Endpoint làm việc với CSDL chính (ORACLE_MONITOR_*) kiểm tra trên kết nối
  PRIMARY_CONNECTION_NAME; endpoint nhận tham số target kiểm tra trên từng target.
- Tạo user / cấp quyền / phát token: dùng CLI `python manage_auth.py` (xem README).
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

import db_store as ts
import session_manager
from config import ORACLE_DSN, ORACLE_USER, PRIMARY_CONNECTION_NAME

TOKEN_PREFIX = "oim_"
ROLES = ("viewer", "operator", "admin")

_bearer = HTTPBearer(auto_error=False, description="API token tạo bằng manage_auth.py")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------
# Khởi tạo
# ---------------------------------------------------------------

def ensure_primary_connection():
    """Đăng ký CSDL chính vào bảng connections (nếu chưa có) để có thể cấp quyền RBAC
    trên nó — rbac_permissions có FK tới connections(name). Không ghi đè nếu đã tồn tại."""
    with ts.get_conn() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO connections (name, dsn, username, env, note, created_at) "
            "VALUES (?,?,?,?,?,?)",
            (PRIMARY_CONNECTION_NAME, ORACLE_DSN, ORACLE_USER, "primary",
             "CSDL chính (ORACLE_MONITOR_*) — tự đăng ký bởi auth.py", _now().isoformat()),
        )


# ---------------------------------------------------------------
# Quản lý token (dùng bởi manage_auth.py)
# ---------------------------------------------------------------

def issue_token(username: str, label: str = "", expires_days: int | None = None) -> str:
    """Tạo token mới cho user đã tồn tại. Trả về token dạng plaintext — CHỈ hiển thị 1 lần."""
    with ts.get_conn() as conn:
        if not conn.execute("SELECT 1 FROM rbac_users WHERE username=?", (username,)).fetchone():
            raise ValueError(f"User '{username}' chưa tồn tại — tạo bằng `manage_auth.py create-user` trước")
        token = TOKEN_PREFIX + secrets.token_urlsafe(32)
        expires_at = (_now() + timedelta(days=expires_days)).isoformat() if expires_days is not None else None
        conn.execute(
            "INSERT INTO api_tokens (token_hash, username, label, created_at, expires_at) VALUES (?,?,?,?,?)",
            (_hash(token), username, label, _now().isoformat(), expires_at),
        )
    return token


def revoke_token(token_id: int) -> bool:
    with ts.get_conn() as conn:
        cur = conn.execute(
            "UPDATE api_tokens SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
            (_now().isoformat(), token_id),
        )
        return cur.rowcount > 0


def list_tokens(username: str | None = None) -> list[dict]:
    sql = ("SELECT id, username, label, created_at, expires_at, last_used_at, revoked_at "
           "FROM api_tokens")
    params: tuple = ()
    if username:
        sql += " WHERE username=?"
        params = (username,)
    with ts.get_conn() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY id", params).fetchall()]


def resolve_token(token: str | None) -> str | None:
    """Trả về username nếu token hợp lệ (tồn tại, chưa thu hồi, chưa hết hạn), ngược lại None."""
    if not token or not token.startswith(TOKEN_PREFIX):
        return None
    now = _now()
    with ts.get_conn() as conn:
        row = conn.execute(
            "SELECT id, username, expires_at, revoked_at FROM api_tokens WHERE token_hash=?",
            (_hash(token),),
        ).fetchone()
        if not row or row["revoked_at"]:
            return None
        if row["expires_at"] and datetime.fromisoformat(row["expires_at"]) <= now:
            return None
        conn.execute("UPDATE api_tokens SET last_used_at=? WHERE id=?", (now.isoformat(), row["id"]))
        return row["username"]


# ---------------------------------------------------------------
# FastAPI dependencies
# ---------------------------------------------------------------

def current_user(creds: HTTPAuthorizationCredentials | None = Security(_bearer)) -> str:
    username = resolve_token(creds.credentials if creds else None)
    if not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Thiếu hoặc sai API token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return username


def ensure_role(username: str, connection_name: str, role: str):
    """Ném 403 nếu user không có role tối thiểu `role` trên `connection_name`."""
    if not session_manager.check_permission(username, connection_name, role):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Cần quyền '{role}' trên kết nối '{connection_name}'",
        )


def require(role: str):
    """Dependency: yêu cầu role tối thiểu trên CSDL chính. Trả về username đã xác thực."""
    if role not in ROLES:
        raise ValueError(f"role không hợp lệ: {role}")

    def _dep(username: str = Depends(current_user)) -> str:
        ensure_role(username, PRIMARY_CONNECTION_NAME, role)
        return username

    return _dep
