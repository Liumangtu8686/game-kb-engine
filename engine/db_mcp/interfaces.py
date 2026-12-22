"""db_mcp 抽象接口定义（面向接口编程与依赖注入）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from engine.db_mcp.schemas import (
    DescribeTableResponse,
    ExecuteReadOnlySQLResponse,
    GuardedSQL,
    HealthResponse,
    ListTablesResponse,
    QueryTableResponse,
    RawQueryResult,
    SearchSchemaResponse,
)


class BaseSQLGuard(ABC):
    """SQL 只读 AST 安全守卫抽象基类。"""

    @abstractmethod
    def validate_and_rewrite(self, sql: str) -> GuardedSQL:
        """校验 SQL 严格只读并执行 LIMIT 封顶改写。"""


class BaseMySQLAdapter(ABC):
    """MySQL 只读执行适配器抽象基类。"""

    @abstractmethod
    async def execute_readonly(
        self,
        sql: str,
        params: tuple[Any, ...] = (),
        max_rows: int | None = None,
    ) -> RawQueryResult:
        """在只读会话中执行查询并应用行数/单元格/字节预算裁剪。"""

    @abstractmethod
    async def execute_metadata_query(
        self,
        sql: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]:
        """内部执行参数化 information_schema 元数据查询。"""

    @abstractmethod
    async def health_check(self) -> tuple[bool, str, str]:
        """探测 MySQL 连通性，返回 (reachable, version, detail)。"""

    @abstractmethod
    def close(self) -> None:
        """释放适配器持有的资源。"""


class BaseDBService(ABC):
    """只读数据库服务抽象基类。"""

    @abstractmethod
    async def list_tables(
        self,
        schema: str = "",
        keyword: str = "",
        limit: int | None = None,
    ) -> ListTablesResponse:
        """列出指定或默认 schema 下的表摘要。"""

    @abstractmethod
    async def describe_table(self, table_name: str, schema: str = "") -> DescribeTableResponse:
        """获取表结构、列注释与主键信息。"""

    @abstractmethod
    async def search_schema(
        self,
        keyword: str,
        schema: str = "",
        limit: int | None = None,
    ) -> SearchSchemaResponse:
        """按关键词搜索表名、表注释、列名与列注释。"""

    @abstractmethod
    async def query_table(
        self,
        table_name: str,
        filters: dict[str, Any] | None = None,
        columns: list[str] | None = None,
        limit: int | None = None,
        schema: str = "",
    ) -> QueryTableResponse:
        """结构化等值过滤与投影查询单表数据。"""

    @abstractmethod
    async def execute_readonly_sql(self, sql: str) -> ExecuteReadOnlySQLResponse:
        """经 SQLReadOnlyGuard 校验后执行只读 SQL。"""

    @abstractmethod
    async def health_check(self) -> HealthResponse:
        """返回服务与 MySQL 只读探活状态。"""
