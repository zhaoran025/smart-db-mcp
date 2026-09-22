from sqlalchemy import text


def get_table_list(conn, schema: str) -> list:
    sql = text(
        "SELECT 'main' AS OWNER, NAME AS TABLE_NAME, '' AS COMMENTS "
        "FROM sqlite_master "
        "WHERE TYPE = 'table' AND NAME NOT LIKE 'sqlite_%' "
        "ORDER BY NAME"
    )
    rows = conn.execute(sql).fetchall()
    return [
        {
            "owner": r[0],
            "table_name": r[1],
            "comment": r[2] or "",
        }
        for r in rows
    ]


def get_table_ddl(conn, schema: str, table_name: str) -> str:
    tbl_sql = text("SELECT SQL FROM sqlite_master WHERE TYPE = 'table' AND NAME = :name")
    tbl_row = conn.execute(tbl_sql, {"name": table_name}).fetchone()
    if not tbl_row:
        return f"-- 表 {table_name} 不存在"

    ddl = tbl_row[0]

    col_sql = text(f"PRAGMA table_info(\"{table_name}\")")
    col_rows = conn.execute(col_sql).fetchall()

    lines = [f"-- 表: {table_name}"]
    lines.append(ddl)
    lines.append("")

    comment_lines = []
    for r in col_rows:
        cid, col_name, col_type, notnull, default_val, pk = r
        null_str = "NOT NULL" if notnull else "NULL"
        pk_str = " [PK]" if pk else ""
        default_str = f"DEFAULT {default_val}" if default_val is not None else ""
        comment_lines.append(f"    -- {col_name}: {col_type} {null_str} {default_str}{pk_str}".rstrip())

    if comment_lines:
        lines.append("-- 字段说明:")
        lines.extend(comment_lines)

    return "\n".join(lines)


def get_column_enum(conn, schema: str, table_name: str, column_name: str, keyword: str = "") -> list:
    full_table = f'"{table_name}"'

    if keyword:
        sql = text(
            f'SELECT DISTINCT "{column_name}" FROM {full_table} '
            f'WHERE "{column_name}" LIKE :kw AND "{column_name}" IS NOT NULL LIMIT 30'
        )
        rows = conn.execute(sql, {"kw": f"%{keyword}%"}).fetchall()
    else:
        sql = text(
            f'SELECT DISTINCT "{column_name}" FROM {full_table} '
            f'WHERE "{column_name}" IS NOT NULL LIMIT 30'
        )
        rows = conn.execute(sql).fetchall()

    return [str(r[0]) for r in rows]


def get_table_sample(conn, schema: str, table_name: str) -> list:
    full_table = f'"{table_name}"'

    sql = text(f"SELECT * FROM {full_table} LIMIT 3")
    result = conn.execute(sql)
    columns = list(result.keys())
    rows = result.fetchall()

    return [dict(zip(columns, row)) for row in rows]


def verify_sql(conn, sql_str: str) -> dict:
    try:
        wrapped = f"SELECT * FROM ({sql_str}) _verify_tmp_ WHERE 1 = 0"
        conn.execute(text(wrapped))
        return {"valid": True, "error": None}
    except Exception as e:
        return {"valid": False, "error": str(e)}


def execute_sql(conn, sql_str: str, dml_allowed: bool = False) -> dict:
    sql_upper = sql_str.strip().upper()
    is_select = sql_upper.startswith("SELECT") or sql_upper.startswith("WITH")

    if not is_select and not dml_allowed:
        return {"success": False, "message": "当前数据库未授权增删改操作，请在管理页面开启授权"}

    if is_select:
        if "LIMIT" not in sql_upper:
            sql_str = sql_str.rstrip(";") + " LIMIT 100"

    try:
        result = conn.execute(text(sql_str))
        if is_select or sql_upper.startswith("WITH"):
            columns = list(result.keys())
            rows = result.fetchall()
            data = [dict(zip(columns, row)) for row in rows]
            return {"success": True, "type": "query", "data": data, "row_count": len(data)}
        else:
            conn.commit()
            affected = result.rowcount
            return {"success": True, "type": "dml", "affected_rows": affected}
    except Exception as e:
        return {"success": False, "message": str(e)}