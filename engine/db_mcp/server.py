"""db_mcp 服务入口：只读 MySQL MCP 工具注册 + FastAPI Streamable HTTP / stdio 双传输。"""
from __future__ import annotations

import argparse
from contextlib import asynccontextmanager
import logging
import sys
from typing import Any, AsyncIterator

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
import uvicorn

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # pragma: no cover - 兼容旧版 mcp SDK
    from mcp.server.fastmcp import FastMCP as MCPServer

try:
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # pragma: no cover - 兼容旧版 mcp SDK
    try:
        from mcp.server.fastmcp.exceptions import ToolError
    except ImportError:  # pragma: no cover
        class ToolError(RuntimeError):
            """兼容缺少 MCP ToolError 定义的 SDK。"""

from engine.db_mcp.config import DBMCPSettings, load_project_dotenv
from engine.db_mcp.exceptions import DBMCPError
from engine.db_mcp.interfaces import BaseDBService, BaseMySQLAdapter, BaseSQLGuard
from engine.db_mcp.mysql_adapter import PyMySQLReadOnlyAdapter
from engine.db_mcp.schemas import (
    DescribeTableResponse,
    ExecuteReadOnlySQLResponse,
    HealthResponse,
    ListTablesResponse,
    QueryTableResponse,
    SearchSchemaResponse,
)
from engine.db_mcp.service import DBReadOnlyService
from engine.db_mcp.sql_guard import SQLReadOnlyGuard

logger = logging.getLogger(__name__)
_TRANSPORT_HTTP = "http"
_TRANSPORT_STDIO = "stdio"


async def _invoke_db_tool(tool_name: str, coro: Any) -> Any:
    """统一将领域异常与未预期异常收敛为带结构化错误码的 MCP ToolError。"""
    try:
        return await coro
    except DBMCPError as exc:
        logger.warning("db_mcp_tool_error tool=%s code=%s msg=%s", tool_name, exc.code, exc.message)
        raise ToolError(f"[{exc.code}] {exc.message}") from exc
    except Exception as exc:
        logger.exception("db_mcp_tool_unexpected_error tool=%s", tool_name)
        raise ToolError(f"[db_internal_error] 数据库只读工具执行异常: {type(exc).__name__}") from exc


def _register_metadata_tools(mcp: MCPServer, db_service: BaseDBService) -> None:
    @mcp.tool(
        name="db.list_tables",
        description="列出只读业务数据库中的表清单（包含表名、表注释与近似行数，支持关键词过滤）。",
    )
    async def list_tables(
        schema: str = "",
        keyword: str = "",
        limit: int | None = None,
    ) -> ListTablesResponse:
        return await _invoke_db_tool(
            "db.list_tables",
            db_service.list_tables(schema=schema, keyword=keyword, limit=limit),
        )

    @mcp.tool(
        name="db.describe_table",
        description="查看指定表的完整列定义（字段名、类型、是否可空、主键、默认值、列注释）与表注释。",
    )
    async def describe_table(table_name: str, schema: str = "") -> DescribeTableResponse:
        return await _invoke_db_tool(
            "db.describe_table",
            db_service.describe_table(table_name=table_name, schema=schema),
        )

    @mcp.tool(
        name="db.search_schema",
        description="按关键词跨表名、表注释、列名与列注释模糊检索数据库 Schema 元数据。",
    )
    async def search_schema(
        keyword: str,
        schema: str = "",
        limit: int | None = None,
    ) -> SearchSchemaResponse:
        return await _invoke_db_tool(
            "db.search_schema",
            db_service.search_schema(keyword=keyword, schema=schema, limit=limit),
        )


def _register_query_tools(mcp: MCPServer, db_service: BaseDBService) -> None:
    @mcp.tool(
        name="db.query_table",
        description="对指定单表执行参数化等值过滤与列投影只读查询，自动返回主键与裁剪标记。",
    )
    async def query_table(
        table_name: str,
        filters: dict[str, Any] | None = None,
        columns: list[str] | None = None,
        limit: int | None = None,
        schema: str = "",
    ) -> QueryTableResponse:
        return await _invoke_db_tool(
            "db.query_table",
            db_service.query_table(
                table_name=table_name,
                filters=filters,
                columns=columns,
                limit=limit,
                schema=schema,
            ),
        )

    @mcp.tool(
        name="db.execute_readonly_sql",
        description="在 sqlglot AST 只读守卫与会话级只读约束下执行单条只读 SQL（SELECT/SHOW/DESCRIBE/EXPLAIN SELECT）。",
    )
    async def execute_readonly_sql(sql: str) -> ExecuteReadOnlySQLResponse:
        return await _invoke_db_tool(
            "db.execute_readonly_sql",
            db_service.execute_readonly_sql(sql=sql),
        )


def create_mcp_server(db_service: BaseDBService, settings: DBMCPSettings) -> MCPServer:
    """创建并注册只读 db.* MCP 工具集。"""
    mcp = MCPServer(
        name=settings.server_name,
        instructions="只读 MySQL 业务数据库元数据与结构化检索 MCP 服务。",
    )
    _register_metadata_tools(mcp, db_service)
    _register_query_tools(mcp, db_service)
    return mcp


def build_runtime_services(
    settings: DBMCPSettings | None = None,
    adapter: BaseMySQLAdapter | None = None,
    sql_guard: BaseSQLGuard | None = None,
    db_service: BaseDBService | None = None,
) -> tuple[DBMCPSettings, BaseMySQLAdapter, BaseSQLGuard, BaseDBService]:
    """组装 db_mcp 核心依赖（支持测试注入 Mock 组件）。"""
    load_project_dotenv()
    cfg = settings or DBMCPSettings()
    cfg.validate_database_scope()
    active_adapter = adapter or PyMySQLReadOnlyAdapter(settings=cfg)
    active_guard = sql_guard or SQLReadOnlyGuard(
        max_rows=cfg.max_rows,
        blocked_schemas=cfg.blocked_schemas,
        allowed_databases=cfg.allowed_databases,
        default_database=cfg.mysql_database,
    )
    active_service = db_service or DBReadOnlyService(
        adapter=active_adapter,
        sql_guard=active_guard,
        settings=cfg,
    )
    return cfg, active_adapter, active_guard, active_service


def _create_health_router(db_service: BaseDBService) -> APIRouter:
    router = APIRouter()

    @router.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return await db_service.health_check()

    return router


def create_app(
    settings: DBMCPSettings | None = None,
    adapter: BaseMySQLAdapter | None = None,
    sql_guard: BaseSQLGuard | None = None,
    db_service: BaseDBService | None = None,
) -> FastAPI:
    """构建挂载 Streamable HTTP MCP 与 /health 的 FastAPI 应用。"""
    cfg, active_adapter, _, active_service = build_runtime_services(
        settings=settings,
        adapter=adapter,
        sql_guard=sql_guard,
        db_service=db_service,
    )
    mcp = create_mcp_server(active_service, cfg)
    mcp_http_app = mcp.streamable_http_app(
        streamable_http_path=cfg.mcp_path,
        host=cfg.host,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        async with mcp.session_manager.run():
            logger.info(
                "db_mcp started: mcp_path=%s mysql=%s:%d",
                cfg.mcp_path,
                cfg.mysql_host,
                cfg.mysql_port,
            )
            try:
                yield
            finally:
                active_adapter.close()

    app = FastAPI(title="db_mcp", lifespan=lifespan)

    @app.exception_handler(DBMCPError)
    async def handle_domain_error(_request: Request, exc: DBMCPError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.code, "message": exc.message},
        )

    app.include_router(_create_health_router(active_service))
    app.mount("/", mcp_http_app)
    app.state.mcp_server = mcp
    return app


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    cfg = DBMCPSettings()
    parser = argparse.ArgumentParser(description="db_mcp 只读 MySQL 数据库 MCP 服务")
    parser.add_argument("--transport", choices=[_TRANSPORT_HTTP, _TRANSPORT_STDIO], default=_TRANSPORT_HTTP)
    parser.add_argument("--host", default=cfg.host)
    parser.add_argument("--port", type=int, default=cfg.port)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """CLI 启动入口：支持 http（Streamable HTTP + /health）与 stdio 双传输。"""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        stream=sys.stderr,
    )
    args = _parse_args(argv)
    cfg = DBMCPSettings().model_copy(update={"host": args.host, "port": args.port})

    if args.transport == _TRANSPORT_STDIO:
        _, _, _, active_service = build_runtime_services(settings=cfg)
        mcp = create_mcp_server(active_service, cfg)
        mcp.run(transport=_TRANSPORT_STDIO)
        return

    app = create_app(settings=cfg)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
