"""
Mục 3 (phần Object Manager): quản lý toàn diện đối tượng CSDL — Table, Index, View,
Stored Procedure, Function, Trigger, Sequence.

Dùng DBMS_METADATA (có sẵn trong mọi Oracle, không cần license riêng) để lấy DDL —
chính xác hơn tự ráp DDL từ DBA_* views.
"""
import db_oracle

SUPPORTED_TYPES = {
    "TABLE": "TABLE",
    "INDEX": "INDEX",
    "VIEW": "VIEW",
    "PROCEDURE": "PROCEDURE",
    "FUNCTION": "FUNCTION",
    "TRIGGER": "TRIGGER",
    "SEQUENCE": "SEQUENCE",
    "PACKAGE": "PACKAGE",
    "PACKAGE_BODY": "PACKAGE_BODY",
}


def list_objects(schema: str, object_type: str | None = None) -> list[dict]:
    """Liệt kê object theo schema, lọc theo loại nếu có."""
    sql = """
        SELECT object_name, object_type, status, created, last_ddl_time
        FROM all_objects
        WHERE owner = :schema
    """
    params = {"schema": schema.upper()}
    if object_type:
        sql += " AND object_type = :otype"
        params["otype"] = SUPPORTED_TYPES.get(object_type.upper(), object_type.upper())
    sql += " ORDER BY object_type, object_name"
    return db_oracle._fetch_all(sql, params)


def get_ddl(schema: str, object_name: str, object_type: str) -> str:
    """Lấy DDL đầy đủ của 1 object qua DBMS_METADATA.GET_DDL."""
    otype = SUPPORTED_TYPES.get(object_type.upper())
    if not otype:
        raise ValueError(f"Loại object không hỗ trợ: {object_type}")

    pool = db_oracle.init_pool()
    with pool.acquire() as conn:
        cur = conn.cursor()
        clob_var = cur.var(str)
        cur.execute(
            "BEGIN :ddl := DBMS_METADATA.GET_DDL(:otype, :oname, :oschema); END;",
            {"ddl": clob_var, "otype": otype, "oname": object_name.upper(), "oschema": schema.upper()},
        )
        return clob_var.getvalue()


def table_columns(schema: str, table_name: str) -> list[dict]:
    return db_oracle._fetch_all("""
        SELECT column_name, data_type, data_length, nullable, data_default
        FROM all_tab_columns
        WHERE owner = :schema AND table_name = :tname
        ORDER BY column_id
    """, {"schema": schema.upper(), "tname": table_name.upper()})


def dependent_objects(schema: str, object_name: str) -> list[dict]:
    """Các object phụ thuộc vào object này — kiểm tra trước khi drop/sửa."""
    return db_oracle._fetch_all("""
        SELECT owner, name, type, referenced_owner, referenced_name, referenced_type
        FROM all_dependencies
        WHERE referenced_owner = :schema AND referenced_name = :oname
    """, {"schema": schema.upper(), "oname": object_name.upper()})


def drop_object(schema: str, object_name: str, object_type: str, confirm: bool = False):
    """Xoá object — bắt buộc confirm=True để tránh gọi nhầm qua API."""
    if not confirm:
        raise ValueError("Phải truyền confirm=True để thực hiện DROP")
    otype_sql = {"TABLE": "TABLE", "INDEX": "INDEX", "VIEW": "VIEW", "SEQUENCE": "SEQUENCE",
                 "PROCEDURE": "PROCEDURE", "FUNCTION": "FUNCTION", "TRIGGER": "TRIGGER"}.get(object_type.upper())
    if not otype_sql:
        raise ValueError(f"Loại object không hỗ trợ DROP qua API: {object_type}")

    pool = db_oracle.init_pool()
    with pool.acquire() as conn:
        cur = conn.cursor()
        # Dùng identifier đã validate theo whitelist ký tự để tránh SQL injection qua tên object
        for ident in (schema, object_name):
            if not ident.replace("_", "").isalnum():
                raise ValueError(f"Tên không hợp lệ: {ident}")
        cur.execute(f'DROP {otype_sql} "{schema.upper()}"."{object_name.upper()}"')
        conn.commit()
