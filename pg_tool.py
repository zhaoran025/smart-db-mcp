from sqlalchemy import text

_DEFAULT_SCHEMA = "public"
_EXCLUDED_SCHEMAS = "('pg_catalog', 'information_schema')"
_EXCLUDED_LIKE = "NOT LIKE 'pg\\_%'"


def get_table_list(conn, schema: str) -> list:
    sql = text(
        "SELECT n.nspname, c.relname, d.description "
        "FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "LEFT JOIN pg_description d ON d.objoid = c.oid AND d.objsubid = 0 "
        "WHERE c.relkind IN ('r', 'p') "
        f"AND n.nspname NOT IN {_EXCLUDED_SCHEMAS} "
        f"AND n.nspname {_EXCLUDED_LIKE} "
        "ORDER BY n.nspname, c.relname"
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
    owner, tbl = _resolve_schema_and_table(conn, schema, table_name)

    col_sql = text(
        "SELECT a.attname, pg_catalog.format_type(a.atttypid, a.atttypmod), "
        "a.attnotnull, pg_get_expr(ad.adbin, ad.adrelid), d.description "
        "FROM pg_attribute a "
        "JOIN pg_class c ON a.attrelid = c.oid "
        "JOIN pg_namespace n ON c.relnamespace = n.oid "
        "LEFT JOIN pg_attrdef ad ON ad.adrelid = a.attrelid AND ad.adnum = a.attnum "
        "LEFT JOIN pg_description d ON d.objoid = a.attrelid AND d.objsubid = a.attnum "
        "WHERE n.nspname = :owner AND c.relname = :table_name "
        "AND a.attnum > 0 AND NOT a.attisdropped "
        "ORDER BY a.attnum"
    )
    rows = conn.execute(col_sql, {"owner": owner, "table_name": tbl}).fetchall()
    if not rows:
        return f"-- 表 {owner}.{tbl} 不存在"

    tbl_sql = text(
        "SELECT d.description "
        "FROM pg_class c "
        "JOIN pg_namespace n ON c.relnamespace = n.oid "
        "LEFT JOIN pg_description d ON d.objoid = c.oid AND d.objsubid = 0 "
        "WHERE n.nspname = :owner AND c.relname = :table_name"
    )
    tbl_row = conn.execute(tbl_sql, {"owner": owner, "table_name": tbl}).fetchone()
    table_comment = tbl_row[0] if tbl_row else ""

    lines = [f"-- 表: {owner}.{tbl}"]
    if table_comment:
        lines[0] += f"  ({table_comment})"
    lines.append(f'CREATE TABLE "{owner}"."{tbl}" (')

    col_defs = []
    for r in rows:
        col_name, data_type, not_null, default_val, comment = r
        null_str = "NOT NULL" if not_null else "NULL"
        default_str = f"DEFAULT {default_val}" if default_val is not None else ""
        comment_str = f"-- {comment}" if comment else ""
        col_defs.append(f'    "{col_name}" {data_type} {null_str} {default_str} {comment_str}'.rstrip())

    lines.append(",\n".join(col_defs))
    lines.append(");")

    pk_sql = text(
        "SELECT kcu.column_name "
        "FROM information_schema.table_constraints tc "
        "JOIN information_schema.key_column_usage kcu "
        "ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema "
        "WHERE tc.constraint_type = 'PRIMARY KEY' "
        "AND tc.table_schema = :owner AND tc.table_name = :table_name "
        "ORDER BY kcu.ordinal_position"
    )
    pk_rows = conn.execute(pk_sql, {"owner": owner, "table_name": tbl}).fetchall()
    if pk_rows:
        pk_cols = ", ".join(f'"{r[0]}"' for r in pk_rows)
        lines.append(f'ALTER TABLE "{owner}"."{tbl}" ADD PRIMARY KEY ({pk_cols});')

    return "\n".join(lines)


def get_column_enum(conn, schema: str, table_name: str, column_name: str, keyword: str = "") -> list:
    owner, tbl = _resolve_schema_and_table(conn, schema, table_name)
    full_table = f'"{owner}"."{tbl}"'

    if keyword:
        sql = text(
            f'SELECT DISTINCT "{column_name}" FROM {full_table} '
            f'WHERE CAST("{column_name}" AS text) LIKE :kw AND "{column_name}" IS NOT NULL LIMIT 30'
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
    owner, tbl = _resolve_schema_and_table(conn, schema, table_name)
    full_table = f'"{owner}"."{tbl}"'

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


def _resolve_schema_and_table(conn, schema: str, table_name: str) -> tuple:
    owner = schema or _DEFAULT_SCHEMA
    tbl = table_name

    if "." in table_name:
        parts = table_name.split(".", 1)
        owner = parts[0]
        tbl = parts[1]
    else:
        chk = text(
            "SELECT n.nspname FROM pg_class c "
            "JOIN pg_namespace n ON c.relnamespace = n.oid "
            "WHERE c.relname = :t AND c.relkind IN ('r', 'p') "
            f"AND n.nspname NOT IN {_EXCLUDED_SCHEMAS} "
            f"AND n.nspname {_EXCLUDED_LIKE} "
            "ORDER BY CASE WHEN n.nspname = 'public' THEN 0 ELSE 1 END, n.nspname "
            "LIMIT 1"
        )
        row = conn.execute(chk, {"t": table_name}).fetchone()
        if row:
            owner = row[0]
        else:
            owner = _DEFAULT_SCHEMA

    return owner, tbl
