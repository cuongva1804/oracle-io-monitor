"""
Mục 4: So sánh và đồng bộ Schema/Dữ liệu giữa 2+ CSDL, hoặc với baseline snapshot offline.

- Schema compare: lấy DDL qua DBMS_METADATA rồi text-diff (không cần Change Management
  Pack — DBMS_COMPARISON có license riêng nên tránh dùng để bản demo chạy được ngay).
- Data compare: so sánh row count + checksum (ORA_HASH) theo từng bảng, đủ để phát hiện
  khác biệt mà không cần kéo toàn bộ dữ liệu qua mạng.
- Snapshot offline: dump toàn bộ DDL của 1 schema ra JSON, lưu làm baseline để so sánh
  sau này mà không cần kết nối sống tới CSDL gốc.
"""
import json
import difflib
from datetime import datetime, timezone

import connections
import object_manager
import db_store as ts


# ---------------------------------------------------------------
# Schema compare — 2 CSDL đang sống
# ---------------------------------------------------------------

def compare_schema_live(target_a: str, target_b: str, schema: str) -> dict:
    objs_a = {(o["object_name"], o["object_type"]) for o in
              connections.run_query(target_a, "SELECT object_name, object_type FROM all_objects WHERE owner=:s",
                                     {"s": schema.upper()})}
    objs_b = {(o["object_name"], o["object_type"]) for o in
              connections.run_query(target_b, "SELECT object_name, object_type FROM all_objects WHERE owner=:s",
                                     {"s": schema.upper()})}

    only_in_a = sorted(objs_a - objs_b)
    only_in_b = sorted(objs_b - objs_a)
    common = objs_a & objs_b

    diffs = []
    for name, otype in common:
        if otype not in object_manager.SUPPORTED_TYPES:
            continue
        try:
            ddl_a = _get_ddl_from(target_a, schema, name, otype)
            ddl_b = _get_ddl_from(target_b, schema, name, otype)
        except Exception:
            continue
        if ddl_a != ddl_b:
            diff_lines = list(difflib.unified_diff(
                ddl_a.splitlines(), ddl_b.splitlines(),
                fromfile=f"{target_a}:{name}", tofile=f"{target_b}:{name}", lineterm="",
            ))
            diffs.append({"object_name": name, "object_type": otype, "diff": diff_lines})

    return {
        "only_in_a": [{"name": n, "type": t} for n, t in only_in_a],
        "only_in_b": [{"name": n, "type": t} for n, t in only_in_b],
        "changed": diffs,
    }


def _get_ddl_from(target: str, schema: str, name: str, otype: str) -> str:
    rows = connections.run_query(
        target,
        "SELECT DBMS_METADATA.GET_DDL(:otype, :oname, :oschema) AS ddl FROM dual",
        {"otype": otype, "oname": name, "oschema": schema.upper()},
    )
    return rows[0]["ddl"] if rows else ""


def generate_sync_script(diff_result: dict, direction: str = "a_to_b") -> str:
    """Sinh script đồng bộ đơn giản: tạo object thiếu bên B, cảnh báo object đã đổi cần review tay."""
    lines = ["-- Script đồng bộ tự sinh — REVIEW KỸ trước khi chạy trên production", ""]
    missing = diff_result["only_in_a"] if direction == "a_to_b" else diff_result["only_in_b"]
    for obj in missing:
        lines.append(f"-- TODO: tạo object thiếu: {obj['type']} {obj['name']}")
        lines.append(f"-- (lấy DDL qua object_manager.get_ddl() rồi dán vào đây)")
        lines.append("")
    for d in diff_result["changed"]:
        lines.append(f"-- CẢNH BÁO: {d['object_type']} {d['object_name']} khác nhau giữa 2 bên, "
                      f"cần review thủ công phần diff trước khi đồng bộ (có thể ALTER thay vì DROP+CREATE)")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------
# Snapshot offline — baseline cố định
# ---------------------------------------------------------------

def create_snapshot(target: str, schema: str, snapshot_name: str) -> int:
    """Chụp toàn bộ DDL của 1 schema, lưu làm baseline offline."""
    objs = connections.run_query(
        target, "SELECT object_name, object_type FROM all_objects WHERE owner=:s",
        {"s": schema.upper()},
    )
    ddl_map = {}
    for o in objs:
        if o["object_type"] not in object_manager.SUPPORTED_TYPES:
            continue
        try:
            ddl_map[f'{o["object_type"]}::{o["object_name"]}'] = _get_ddl_from(
                target, schema, o["object_name"], o["object_type"])
        except Exception:
            continue

    with ts.get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO schema_snapshots (name, schema_name, source_target, ddl_map, created_at) VALUES (?,?,?,?,?)",
            (snapshot_name, schema, target, json.dumps(ddl_map), datetime.now(timezone.utc).isoformat()),
        )
        return cur.lastrowid


def compare_with_snapshot(target: str, schema: str, snapshot_name: str) -> dict:
    with ts.get_conn() as conn:
        cur = conn.execute(
            "SELECT ddl_map FROM schema_snapshots WHERE name=? ORDER BY created_at DESC LIMIT 1",
            (snapshot_name,),
        )
        row = cur.fetchone()
        if not row:
            raise ValueError(f"Snapshot '{snapshot_name}' không tồn tại")
        baseline = json.loads(row["ddl_map"])

    current_objs = connections.run_query(
        target, "SELECT object_name, object_type FROM all_objects WHERE owner=:s",
        {"s": schema.upper()},
    )
    current_keys = {f'{o["object_type"]}::{o["object_name"]}' for o in current_objs
                    if o["object_type"] in object_manager.SUPPORTED_TYPES}
    baseline_keys = set(baseline.keys())

    added = sorted(current_keys - baseline_keys)
    removed = sorted(baseline_keys - current_keys)
    changed = []
    for key in current_keys & baseline_keys:
        otype, name = key.split("::", 1)
        current_ddl = _get_ddl_from(target, schema, name, otype)
        if current_ddl != baseline[key]:
            diff_lines = list(difflib.unified_diff(
                baseline[key].splitlines(), current_ddl.splitlines(),
                fromfile=f"baseline:{name}", tofile=f"current:{name}", lineterm="",
            ))
            changed.append({"key": key, "diff": diff_lines})

    return {"added_since_baseline": added, "removed_since_baseline": removed, "changed": changed}


# ---------------------------------------------------------------
# Data compare — row count + checksum, không kéo full data
# ---------------------------------------------------------------

def compare_table_data(target_a: str, target_b: str, schema: str, table: str, pk_column: str) -> dict:
    """So sánh nhanh bằng row count + checksum tổng (ORA_HASH). Nếu lệch, mới cần đối
    chiếu chi tiết theo từng khối PK (không làm ở bản skeleton này để tránh kéo full data)."""
    sql = f"""
        SELECT COUNT(*) AS row_count,
               STANDARD_HASH(LISTAGG(ORA_HASH({pk_column}), ',') WITHIN GROUP (ORDER BY {pk_column}), 'SHA256') AS checksum
        FROM "{schema.upper()}"."{table.upper()}"
    """
    row_a = connections.run_query(target_a, sql)[0]
    row_b = connections.run_query(target_b, sql)[0]
    return {
        "table": table, "match": row_a == row_b,
        "target_a": row_a, "target_b": row_b,
    }
