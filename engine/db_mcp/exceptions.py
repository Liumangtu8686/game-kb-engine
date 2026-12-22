"""db_mcp 领域异常定义。"""
from __future__ import annotations


class DBMCPError(Exception):
    """db_mcp 基础领域异常。"""

    def __init__(self, message: str, code: str = "db_mcp_error", status_code: int = 500) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class SQLGuardViolationError(DBMCPError):
    """SQL 只读安全守卫拦截异常。"""

    def __init__(self, message: str, code: str = "sql_guard_violation") -> None:
        super().__init__(message, code=code, status_code=400)


class BlockedSchemaError(SQLGuardViolationError):
    """禁止访问受保护系统 Schema。"""

    def __init__(self, schema_name: str) -> None:
        super().__init__(f"禁止访问系统 Schema: {schema_name}", code="blocked_schema")
        self.status_code = 403


class InvalidIdentifierError(DBMCPError):
    """非法表名、列名或 Schema 标识符。"""

    def __init__(self, identifier_kind: str, value: str) -> None:
        super().__init__(
            f"非法 {identifier_kind} 标识符: {value!r}",
            code="invalid_identifier",
            status_code=400,
        )


class SchemaNotConfiguredError(DBMCPError):
    """未指定 schema 且未配置默认 MYSQL_DATABASE。"""

    def __init__(self) -> None:
        super().__init__(
            "未指定数据库 schema，请传入 schema 参数或配置 MYSQL_DATABASE",
            code="schema_not_configured",
            status_code=400,
        )


class DatabaseNotAllowedError(DBMCPError):
    """请求的数据库不在 db_mcp 白名单内。"""

    def __init__(self, database_name: str) -> None:
        super().__init__(
            f"数据库不在允许白名单中: {database_name}",
            code="database_not_allowed",
            status_code=403,
        )


class TableNotFoundError(DBMCPError):
    """目标数据表不存在。"""

    def __init__(self, schema_name: str, table_name: str) -> None:
        super().__init__(
            f"数据表不存在: {schema_name}.{table_name}",
            code="table_not_found",
            status_code=404,
        )


class DBConnectionError(DBMCPError):
    """MySQL 连接失败。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="db_connection_error", status_code=503)


class DBQueryExecutionError(DBMCPError):
    """MySQL 只读查询执行失败。"""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="db_query_execution_error", status_code=500)
