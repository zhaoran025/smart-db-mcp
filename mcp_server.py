import sys
import os
import json
from mcp.server.fastmcp import FastMCP

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from database import init_db, get_session
from crypto import decrypt
from db_connector import get_engine
from sqlalchemy import text
import dm_tool
import mysql_tool
import sqlite_tool
import pg_tool

init_db()

mcp = FastMCP("SmartDB")

_CONFIG_SQL = "SELECT id, db_type, host, port, username, password, database, name, dml_allowed FROM database_config"


def _row_to_config(row) -> dict:
    db_id, db_type, host, port, username, encrypted_pwd, database, name, dml_allowed = row
    pwd = decrypt(encrypted_pwd) if encrypted_pwd else ""
    return {
        "id": db_id,
        "db_type": db_type,
        "host": host,
        "port": port,
        "username": username,
        "password": pwd,
        "database": database,
        "name": name,
        "dml_allowed": bool(dml_allowed),
    }


def _get_config_by_id(db_id: int) -> dict:
    with get_session() as session:
        row = session.execute(text(f"{_CONFIG_SQL} WHERE id = :id"), {"id": db_id}).fetchone()
        if not row:
            raise ValueError(f"数据库配置ID [{db_id}] 不存在")
        return _row_to_config(row)


@mcp.tool()
def get_database_list() -> str:
    """查询当前已开启（启用MCP）的所有数据库列表。
    后续所有查询都需要携带对应的 db_id，请先调用本接口获取。

    Returns:
        数据库列表，每项包含 db_id（数据库ID，查询时必传）、name（配置名称）、
        db_type（数据库类型）、database（库名/文件路径）、dml_allowed（是否允许增删改）
    """
    with get_session() as session:
        rows = session.execute(text(
            "SELECT id, name, db_type, database, dml_allowed "
            "FROM database_config WHERE is_active = 1 ORDER BY id"
        )).fetchall()
        data = [
            {
                "db_id": r[0],
                "name": r[1],
                "db_type": r[2],
                "database": r[3],
                "dml_allowed": bool(r[4]),
            }
            for r in rows
        ]
        if not data:
            return json.dumps({"error": "当前没有已开启的数据库，请先在管理页面启用MCP"}, ensure_ascii=False)
        return json.dumps(data, ensure_ascii=False)


@mcp.tool()
def get_table_list(db_id: int) -> str:
    """查询数据库中所有表的列表。
    返回每个表的 owner、表名和注释，用于了解数据库中有哪些表。

    Args:
        db_id: 数据库ID，通过 get_database_list 获取

    Returns:
        表列表，每项包含 owner（所属模式）、table_name（表名）、comment（表注释）
    """
    config = _get_config_by_id(db_id)
    eng = get_engine(config)
    with eng.connect() as conn:
        if config["db_type"] == "dm":
            data = dm_tool.get_table_list(conn, config["database"])
        elif config["db_type"] in ("mysql", "gbase_8a"):
            data = mysql_tool.get_table_list(conn, config["database"])
        elif config["db_type"] in ("pg", "postgres", "postgresql", "gbase_8c"):
            data = pg_tool.get_table_list(conn, config["database"])
        elif config["db_type"] == "sqlite":
            data = sqlite_tool.get_table_list(conn, config["database"])
        else:
            return json.dumps({"error": f"数据库类型 [{config['db_type']}] 暂不支持查表列表"}, ensure_ascii=False)
        return json.dumps(data, ensure_ascii=False)


@mcp.tool()
def get_table_ddl(table_name: str, db_id: int) -> str:
    """获取指定表的字段结构（DDL），包含字段名、类型和业务含义描述。
    拿到字段信息后可用于生成 SQL 的 SELECT 字句和 WHERE 条件。

    Args:
        table_name: 表名（中文或英文均可，支持 OWNER.TABLE 格式）
        db_id: 数据库ID，通过 get_database_list 获取

    Returns:
        DDL 文本，包含所有字段定义和业务描述注释
    """
    config = _get_config_by_id(db_id)
    eng = get_engine(config)
    with eng.connect() as conn:
        if config["db_type"] == "dm":
            ddl = dm_tool.get_table_ddl(conn, config["database"], table_name)
        elif config["db_type"] in ("mysql", "gbase_8a"):
            ddl = mysql_tool.get_table_ddl(conn, config["database"], table_name)
        elif config["db_type"] in ("pg", "postgres", "postgresql", "gbase_8c"):
            ddl = pg_tool.get_table_ddl(conn, config["database"], table_name)
        elif config["db_type"] == "sqlite":
            ddl = sqlite_tool.get_table_ddl(conn, config["database"], table_name)
        else:
            return f"数据库类型 [{config['db_type']}] 暂不支持查表结构"
        return ddl


@mcp.tool()
def get_column_enum(table_name: str, column_name: str, db_id: int, column_value: str = "") -> str:
    """查询指定字段的枚举/字典值（最多返回30条去重值）。
    用于在生成 SQL 的 WHERE 条件时确认字段的合法取值范围。
    字段的枚举信息通常也会附在 DDL 的注释中，若 DDL 中已有则无需重复调用。

    Args:
        table_name: 表名
        column_name: 字段名（从 get_table_ddl 返回的字段中选取）
        db_id: 数据库ID，通过 get_database_list 获取
        column_value: 可选，枚举值关键字，有值时直接用该值 LIKE 过滤结果

    Returns:
        字段枚举值列表（格式：值1;值2;值3...），最多30条
    """
    config = _get_config_by_id(db_id)
    eng = get_engine(config)
    with eng.connect() as conn:
        if config["db_type"] == "dm":
            values = dm_tool.get_column_enum(conn, config["database"], table_name, column_name, column_value)
        elif config["db_type"] in ("mysql", "gbase_8a"):
            values = mysql_tool.get_column_enum(conn, config["database"], table_name, column_name, column_value)
        elif config["db_type"] in ("pg", "postgres", "postgresql", "gbase_8c"):
            values = pg_tool.get_column_enum(conn, config["database"], table_name, column_name, column_value)
        elif config["db_type"] == "sqlite":
            values = sqlite_tool.get_column_enum(conn, config["database"], table_name, column_name, column_value)
        else:
            return f"数据库类型 [{config['db_type']}] 暂不支持查枚举值"
        return ";".join(values)


@mcp.tool()
def get_table_simple_data(table_name: str, db_id: int) -> str:
    """获取指定表的前三行数据

    Args:
        table_name: 表名（中文） 必填
        db_id: 数据库ID，通过 get_database_list 获取

    Returns:
        data: 数据
    """
    config = _get_config_by_id(db_id)
    eng = get_engine(config)
    with eng.connect() as conn:
        if config["db_type"] == "dm":
            data = dm_tool.get_table_sample(conn, config["database"], table_name)
        elif config["db_type"] in ("mysql", "gbase_8a"):
            data = mysql_tool.get_table_sample(conn, config["database"], table_name)
        elif config["db_type"] in ("pg", "postgres", "postgresql", "gbase_8c"):
            data = pg_tool.get_table_sample(conn, config["database"], table_name)
        elif config["db_type"] == "sqlite":
            data = sqlite_tool.get_table_sample(conn, config["database"], table_name)
        else:
            return json.dumps({"error": f"数据库类型 [{config['db_type']}] 暂不支持查样例数据"}, ensure_ascii=False)
        return json.dumps(data, ensure_ascii=False, default=str)


@mcp.tool()
def verify_sql(sql: str, db_id: int) -> str:
    """验证sql 正确性

    Args:
        sql: 生成的sql
        db_id: 数据库ID，通过 get_database_list 获取

    Returns:
        data: 数据
    """
    config = _get_config_by_id(db_id)
    eng = get_engine(config)
    with eng.connect() as conn:
        if config["db_type"] == "dm":
            result = dm_tool.verify_sql(conn, sql)
        elif config["db_type"] in ("mysql", "gbase_8a"):
            result = mysql_tool.verify_sql(conn, sql)
        elif config["db_type"] in ("pg", "postgres", "postgresql", "gbase_8c"):
            result = pg_tool.verify_sql(conn, sql)
        elif config["db_type"] == "sqlite":
            result = sqlite_tool.verify_sql(conn, sql)
        else:
            return json.dumps({"valid": False, "error": f"数据库类型 [{config['db_type']}] 暂不支持SQL校验"}, ensure_ascii=False)
        return json.dumps(result, ensure_ascii=False)


@mcp.tool()
def execute_sql(sql: str, db_id: int) -> str:
    """直接执行SQL语句，支持增删改查。
    - 查询语句（SELECT/WITH）自动限制最多返回100行
    - 增删改语句（INSERT/UPDATE/DELETE）需要在管理页面先授权，否则会被拒绝

    Args:
        sql: 要执行的SQL语句
        db_id: 数据库ID，通过 get_database_list 获取

    Returns:
        查询返回数据列表和行数，增删改返回影响行数，未授权返回错误信息
    """
    config = _get_config_by_id(db_id)
    eng = get_engine(config)
    with eng.connect() as conn:
        if config["db_type"] == "dm":
            result = dm_tool.execute_sql(conn, sql, config.get("dml_allowed", False))
        elif config["db_type"] in ("mysql", "gbase_8a"):
            result = mysql_tool.execute_sql(conn, sql, config.get("dml_allowed", False))
        elif config["db_type"] in ("pg", "postgres", "postgresql", "gbase_8c"):
            result = pg_tool.execute_sql(conn, sql, config.get("dml_allowed", False))
        elif config["db_type"] == "sqlite":
            result = sqlite_tool.execute_sql(conn, sql, config.get("dml_allowed", False))
        else:
            return json.dumps({"success": False, "message": f"数据库类型 [{config['db_type']}] 暂不支持执行SQL"}, ensure_ascii=False)
        return json.dumps(result, ensure_ascii=False, default=str)


if __name__ == "__main__":
    mcp.run(transport="stdio")
