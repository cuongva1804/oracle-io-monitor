"""
CLI quản lý user / quyền / API token — chạy trên máy chủ backend (cần quyền đọc-ghi monitor.db).

Ví dụ khởi tạo admin đầu tiên:
    python manage_auth.py create-user admin --display-name "Quản trị viên"
    python manage_auth.py grant admin primary admin
    python manage_auth.py issue-token admin --label "laptop" --expires-days 90

Các lệnh khác:
    python manage_auth.py list-tokens [username]
    python manage_auth.py revoke-token <token_id>
    python manage_auth.py list-permissions <username>
"""
import argparse
import sys

import auth
import db_store as ts
import session_manager


def main(argv=None):
    p = argparse.ArgumentParser(description="Quản lý user / quyền / API token của Oracle I/O Monitor")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("create-user", help="Tạo (hoặc cập nhật tên hiển thị) user")
    s.add_argument("username")
    s.add_argument("--display-name", default="")

    s = sub.add_parser("grant", help="Cấp role cho user trên 1 kết nối")
    s.add_argument("username")
    s.add_argument("connection_name")
    s.add_argument("role", choices=auth.ROLES)

    s = sub.add_parser("list-permissions", help="Liệt kê quyền của user")
    s.add_argument("username")

    s = sub.add_parser("issue-token", help="Phát API token mới (chỉ hiển thị 1 lần)")
    s.add_argument("username")
    s.add_argument("--label", default="")
    s.add_argument("--expires-days", type=int, default=None)

    s = sub.add_parser("list-tokens", help="Liệt kê token (không hiển thị giá trị token)")
    s.add_argument("username", nargs="?")

    s = sub.add_parser("revoke-token", help="Thu hồi token theo id")
    s.add_argument("token_id", type=int)

    args = p.parse_args(argv)

    ts.init_db()
    auth.ensure_primary_connection()

    try:
        if args.cmd == "create-user":
            session_manager.create_user(args.username, args.display_name)
            print(f"Đã tạo user '{args.username}'")
        elif args.cmd == "grant":
            session_manager.grant_permission(args.username, args.connection_name, args.role)
            print(f"Đã cấp '{args.role}' cho '{args.username}' trên '{args.connection_name}'")
        elif args.cmd == "list-permissions":
            for r in session_manager.list_permissions(args.username):
                print(f"{r['connection_name']}\t{r['role']}")
        elif args.cmd == "issue-token":
            token = auth.issue_token(args.username, args.label, args.expires_days)
            print("Token (lưu lại ngay, sẽ không hiển thị lần nữa):")
            print(token)
        elif args.cmd == "list-tokens":
            for t in auth.list_tokens(args.username):
                state = "revoked" if t["revoked_at"] else "active"
                print(f"{t['id']}\t{t['username']}\t{t['label'] or '-'}\t{state}\t"
                      f"expires={t['expires_at'] or 'never'}\tlast_used={t['last_used_at'] or '-'}")
        elif args.cmd == "revoke-token":
            ok = auth.revoke_token(args.token_id)
            print("Đã thu hồi" if ok else "Không tìm thấy token đang hoạt động với id này")
            return 0 if ok else 1
    except Exception as e:  # sqlite3.IntegrityError khi user/kết nối chưa tồn tại, ValueError...
        print(f"Lỗi: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
