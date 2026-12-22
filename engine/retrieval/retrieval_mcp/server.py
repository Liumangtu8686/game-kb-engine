"""retrieval_mcp 服务入口：只读 MCP 工具注册 + FastAPI Streamable HTTP / stdio 双传输。"""
from __future__ import annotations

import os

_CPU_THREAD_ENV_DEFAULTS: tuple[tuple[str, str], ...] = (
    ("OMP_NUM_THREADS", "1"),
    ("MKL_NUM_THREADS", "1"),
    ("OPENBLAS_NUM_THREADS", "1"),
    ("TOKENIZERS_PARALLELISM", "false"),
    ("KMP_DUPLICATE_LIB_OK", "TRUE"),
)
for _env_key, _env_val in _CPU_THREAD_ENV_DEFAULTS:
    os.environ.setdefault(_env_key, _env_val)

import argparse
import asyncio
from contextlib import asynccontextmanager
import logging
import sys
from typing import Any, AsyncIterator, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
import uvicorn

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:  # pragma: no cover - 兼容旧版 mcp SDK
    from mcp.server.fastmcp import FastMCP as MCPServer

from engine.retrieval.rag_core import HybridRetriever, RuntimeRegistry
from engine.retrieval.rag_core.exceptions import InvalidConfigError, RAGCoreError
from engine.retrieval.retrieval_mcp.admin_api import create_admin_router
from engine.retrieval.retrieval_mcp.config import (
    RetrievalMCPSettings,
    StorageBackend,
    VectorBackend,
    load_project_dotenv,
)
from engine.retrieval.retrieval_mcp.doc_service import DocService
from engine.retrieval.retrieval_mcp.embed_executor import get_low_mem_embed_model
from engine.retrieval.retrieval_mcp.exceptions import RetrievalMCPError
from engine.retrieval.retrieval_mcp.golden_qa_store import LocalGoldenQAStore
from engine.retrieval.retrieval_mcp.interfaces import (
    BaseDocService,
    BaseGoldenQAStore,
    BaseParentStore,
    BaseRetrievalConfigStore,
)
from engine.retrieval.retrieval_mcp.parent_store import LocalParentStore
from engine.retrieval.retrieval_mcp.pg_golden_qa_store import PostgresGoldenQAStore
from engine.retrieval.retrieval_mcp.pg_parent_store import PostgresParentStore
from engine.retrieval.retrieval_mcp.pg_pool import ReadOnlyPGPool
from engine.retrieval.retrieval_mcp.pg_retrieval_config_store import PostgresRetrievalConfigStore
from engine.retrieval.retrieval_mcp.pg_vector_retriever import PgVectorHybridRetriever
from engine.retrieval.retrieval_mcp.retrieval_config_store import LocalRetrievalConfigStore
from engine.retrieval.retrieval_mcp.schemas import (
    DocOutlineResponse,
    ListGameDocsResponse,
    ReadDocSectionResponse,
    SearchGameDocsResponse,
    SearchGoldenQAResponse,
)

try:
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # pragma: no cover - 兼容旧版 mcp SDK
    try:
        from mcp.server.fastmcp.exceptions import ToolError
    except ImportError:  # pragma: no cover - 测试环境未安装新版/旧版异常类
        class ToolError(RuntimeError):
            """兼容缺少 MCP ToolError 定义的 SDK。"""


logger = logging.getLogger(__name__)
_TRANSPORT_HTTP = "http"
_TRANSPORT_STDIO = "stdio"


def _register_search_tools(
    mcp: MCPServer,
    doc_service: BaseDocService,
    golden_qa_store: BaseGoldenQAStore,
    settings: RetrievalMCPSettings,
) -> None:
    @mcp.tool(
        name="doc.search_game_docs",
        description="按全局固定检索配置混合检索知识库文档，返回结构化证据片段（不传 top_k 时使用全局固定配置）。",
    )
    async def search_game_docs(
        query: str,
        top_k: int | None = None,
        index_namespace: str | None = None,
    ) -> SearchGameDocsResponse:
        try:
            return await doc_service.search_game_docs(
                query=query,
                top_k=top_k,
                index_namespace=index_namespace,
            )
        except (RetrievalMCPError, RAGCoreError) as exc:
            # MCP SDK 对未预期异常只返回 "Error executing tool"，预期的检索故障保留可操作原因。
            raise ToolError(f"检索知识库失败：{exc}") from exc

    @mcp.tool(
        name="doc.search_golden_qa",
        description="检索人工核实且绑定文档哈希未过期的黄金错题本范例。",
    )
    async def search_golden_qa(
        query: str,
        top_k: int = settings.default_golden_top_k,
        min_score: float = settings.golden_qa_min_score,
    ) -> SearchGoldenQAResponse:
        return await asyncio.to_thread(golden_qa_store.search, query, top_k, min_score)


def _register_browse_tools(mcp: MCPServer, doc_service: BaseDocService) -> None:
    @mcp.tool(
        name="doc.list_game_docs",
        description="列出知识库中的文档清单（支持关键词过滤文件名）。",
    )
    async def list_game_docs(keyword: str = "") -> ListGameDocsResponse:
        return await doc_service.list_game_docs(keyword=keyword)

    @mcp.tool(
        name="doc.get_doc_outline",
        description="获取指定知识库文档的多级标题目录树（level 0/2/3）。",
    )
    async def get_doc_outline(doc_id: str) -> DocOutlineResponse:
        return await doc_service.get_doc_outline(doc_id=doc_id)

    @mcp.tool(
        name="doc.read_doc_section",
        description="精准读取指定文档的某一章节父块或整篇文档原文。",
    )
    async def read_doc_section(
        doc_id: str,
        heading_path: str = "",
        full_doc: bool = False,
    ) -> ReadDocSectionResponse:
        return await doc_service.read_doc_section(
            doc_id=doc_id,
            heading_path=heading_path,
            full_doc=full_doc,
        )


def create_mcp_server(
    doc_service: BaseDocService,
    golden_qa_store: BaseGoldenQAStore,
    settings: RetrievalMCPSettings,
) -> MCPServer:
    """创建并注册只读 doc.* MCP 工具集。"""
    mcp = MCPServer(
        name=settings.server_name,
        instructions="只读知识库文档检索与黄金错题本 MCP 服务。",
    )
    _register_search_tools(mcp, doc_service, golden_qa_store, settings)
    _register_browse_tools(mcp, doc_service)
    return mcp


def _resolve_embed_loader(
    retriever: Any | None,
    fallback_registry: RuntimeRegistry,
) -> Callable[[str], Any]:
    registry = getattr(retriever, "registry", None)
    if retriever is not None and registry is not None and hasattr(registry, "get_embed_model"):
        return registry.get_embed_model
    return get_low_mem_embed_model


def _maybe_create_pg_pool(
    cfg: RetrievalMCPSettings,
    needs_pg_stores: bool,
    needs_pg_retriever: bool,
) -> ReadOnlyPGPool | None:
    if not (needs_pg_stores or needs_pg_retriever):
        return None
    return ReadOnlyPGPool(
        dsn=cfg.database_url,
        min_size=cfg.pg_pool_min_size,
        max_size=cfg.pg_pool_max_size,
        connect_timeout=cfg.pg_connect_timeout_sec,
    )


def _build_default_stores(
    cfg: RetrievalMCPSettings,
    registry: Any,
    embed_loader_by_name: Callable[[str], Any],
    pg_pool: ReadOnlyPGPool | None,
    parent_store: BaseParentStore | None,
    golden_qa_store: BaseGoldenQAStore | None,
    retrieval_config_store: BaseRetrievalConfigStore | None,
) -> tuple[BaseParentStore, BaseGoldenQAStore, BaseRetrievalConfigStore]:
    """按 STORAGE_BACKEND 装配本地或只读 PostgreSQL 存储实例。"""
    if cfg.storage_backend == StorageBackend.POSTGRES and pg_pool is not None:
        store_registry = None if cfg.vector_backend == VectorBackend.PGVECTOR else registry
        p_store = parent_store or PostgresParentStore(pg_pool=pg_pool, registry=store_registry)
        rc_store = retrieval_config_store or PostgresRetrievalConfigStore(
            pg_pool=pg_pool,
            default_refusal_threshold=cfg.refusal_top1_threshold,
        )
        embed_loader = lambda: embed_loader_by_name(rc_store.get_config().embedding_model or cfg.embedding_model)
        qa_store = golden_qa_store or PostgresGoldenQAStore(
            pg_pool=pg_pool,
            parent_store=p_store,
            embed_model_loader=embed_loader,
        )
        return p_store, qa_store, rc_store

    p_store = parent_store or LocalParentStore(parents_path=cfg.parents_path, registry=registry)
    rc_store = retrieval_config_store or LocalRetrievalConfigStore(
        config_path=cfg.retrieval_config_path,
        default_refusal_threshold=cfg.refusal_top1_threshold,
    )
    embed_loader = lambda: embed_loader_by_name(rc_store.get_config().embedding_model or cfg.embedding_model)
    qa_store = golden_qa_store or LocalGoldenQAStore(
        golden_qa_path=cfg.golden_qa_path,
        parent_store=p_store,
        embed_model_loader=embed_loader,
    )
    return p_store, qa_store, rc_store


def _resolve_active_retriever(
    cfg: RetrievalMCPSettings,
    retriever: Any | None,
    pg_pool: ReadOnlyPGPool | None,
    parent_store: BaseParentStore,
    shared_registry: RuntimeRegistry,
    embed_loader: Callable[[str], Any] | None = None,
) -> Any:
    if retriever is not None:
        return retriever
    if cfg.vector_backend == VectorBackend.PGVECTOR:
        assert pg_pool is not None
        bm25_terms = cfg.project_context.glossary.domain_terms if cfg.project_context else ()
        bm25_dir = cfg.project_context.resolve_doc_source_dir() if cfg.project_context else None
        return PgVectorHybridRetriever(
            pg_pool=pg_pool,
            parent_store=parent_store,
            registry=shared_registry,
            embed_model_loader=embed_loader,
            default_namespace=cfg.index_namespace,
            bm25_terms=bm25_terms,
            bm25_data_dir=bm25_dir,
        )
    return HybridRetriever(registry=shared_registry)


def _build_runtime_bundle(
    settings: RetrievalMCPSettings | None = None,
    parent_store: BaseParentStore | None = None,
    golden_qa_store: BaseGoldenQAStore | None = None,
    doc_service: BaseDocService | None = None,
    retriever: Any | None = None,
    retrieval_config_store: BaseRetrievalConfigStore | None = None,
) -> tuple[
    RetrievalMCPSettings,
    BaseParentStore,
    BaseGoldenQAStore,
    BaseDocService,
    BaseRetrievalConfigStore,
    Any,
    Callable[[str], Any],
]:
    load_project_dotenv()
    cfg = settings or RetrievalMCPSettings()
    shared_registry = getattr(retriever, "registry", None) or RuntimeRegistry()
    embed_loader = _resolve_embed_loader(retriever, shared_registry)

    needs_pg_stores = cfg.storage_backend == StorageBackend.POSTGRES and (
        parent_store is None or golden_qa_store is None or retrieval_config_store is None
    )
    needs_pg_retriever = retriever is None and cfg.vector_backend == VectorBackend.PGVECTOR
    pg_pool = _maybe_create_pg_pool(cfg, needs_pg_stores, needs_pg_retriever)

    p_store, qa_store, rc_store = _build_default_stores(
        cfg=cfg,
        registry=shared_registry,
        embed_loader_by_name=embed_loader,
        pg_pool=pg_pool,
        parent_store=parent_store,
        golden_qa_store=golden_qa_store,
        retrieval_config_store=retrieval_config_store,
    )
    if pg_pool is not None:
        setattr(p_store, "_owned_pg_pool", pg_pool)

    active_retriever = _resolve_active_retriever(
        cfg, retriever, pg_pool, p_store, shared_registry, embed_loader=embed_loader
    )
    d_service = doc_service or DocService(
        parent_store=p_store,
        retriever=active_retriever,
        settings=cfg,
        retrieval_config_store=rc_store,
    )
    return cfg, p_store, qa_store, d_service, rc_store, active_retriever, embed_loader


def build_runtime_services(
    settings: RetrievalMCPSettings | None = None,
    parent_store: BaseParentStore | None = None,
    golden_qa_store: BaseGoldenQAStore | None = None,
    doc_service: BaseDocService | None = None,
    retriever: Any | None = None,
    retrieval_config_store: BaseRetrievalConfigStore | None = None,
) -> tuple[RetrievalMCPSettings, BaseParentStore, BaseGoldenQAStore, BaseDocService, BaseRetrievalConfigStore]:
    """组装 retrieval_mcp 核心依赖（支持测试注入 Mock 组件）。"""
    cfg, p_store, qa_store, d_service, rc_store, _, _ = _build_runtime_bundle(
        settings=settings,
        parent_store=parent_store,
        golden_qa_store=golden_qa_store,
        doc_service=doc_service,
        retriever=retriever,
        retrieval_config_store=retrieval_config_store,
    )
    return cfg, p_store, qa_store, d_service, rc_store


def _make_lifespan(mcp: MCPServer, p_store: BaseParentStore, cfg: RetrievalMCPSettings):
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        async with mcp.session_manager.run():
            logger.info(
                "retrieval_mcp started: mcp_path=%s storage=%s vector_backend=%s",
                cfg.mcp_path,
                cfg.storage_backend.value,
                cfg.vector_backend.value if cfg.vector_backend else "",
            )
            try:
                yield
            finally:
                owned_pool = getattr(p_store, "_owned_pg_pool", None)
                if owned_pool is not None:
                    owned_pool.close()

    return lifespan


def create_app(
    settings: RetrievalMCPSettings | None = None,
    parent_store: BaseParentStore | None = None,
    golden_qa_store: BaseGoldenQAStore | None = None,
    doc_service: BaseDocService | None = None,
    retriever: Any | None = None,
    retrieval_config_store: BaseRetrievalConfigStore | None = None,
) -> FastAPI:
    """构建挂载 Streamable HTTP MCP 与本地 Admin API 的 FastAPI 应用。"""
    cfg, p_store, qa_store, d_service, rc_store, active_retriever, embed_loader = _build_runtime_bundle(
        settings=settings,
        parent_store=parent_store,
        golden_qa_store=golden_qa_store,
        doc_service=doc_service,
        retriever=retriever,
        retrieval_config_store=retrieval_config_store,
    )
    mcp = create_mcp_server(d_service, qa_store, cfg)
    mcp_http_app = mcp.streamable_http_app(streamable_http_path=cfg.mcp_path, host=cfg.host)
    app = FastAPI(title="retrieval_mcp", lifespan=_make_lifespan(mcp, p_store, cfg))

    @app.exception_handler(RetrievalMCPError)
    async def handle_domain_error(_request: Request, exc: RetrievalMCPError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.code, "message": exc.message},
        )

    @app.exception_handler(InvalidConfigError)
    async def handle_invalid_config(_request: Request, exc: InvalidConfigError) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content={"error": "invalid_config", "message": str(exc)},
        )

    @app.exception_handler(RAGCoreError)
    async def handle_rag_core_error(_request: Request, exc: RAGCoreError) -> JSONResponse:
        return JSONResponse(
            status_code=502,
            content={"error": "rag_core_error", "message": str(exc)},
        )

    app.include_router(
        create_admin_router(
            p_store,
            qa_store,
            cfg,
            rc_store,
            retriever=active_retriever,
            embed_model_loader=embed_loader,
            pg_pool=getattr(p_store, "_owned_pg_pool", None),
        )
    )
    app.mount("/", mcp_http_app)
    app.state.mcp_server = mcp
    return app


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    cfg = RetrievalMCPSettings()
    parser = argparse.ArgumentParser(description="retrieval_mcp 只读文档检索 MCP 服务")
    parser.add_argument("--transport", choices=[_TRANSPORT_HTTP, _TRANSPORT_STDIO], default=_TRANSPORT_HTTP)
    parser.add_argument("--host", default=cfg.host)
    parser.add_argument("--port", type=int, default=cfg.port)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """CLI 启动入口：支持 http（Streamable HTTP + Admin API）与 stdio 双传输。"""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        stream=sys.stderr,
    )
    args = _parse_args(argv)
    cfg = RetrievalMCPSettings().model_copy(update={"host": args.host, "port": args.port})

    if args.transport == _TRANSPORT_STDIO:
        _, _, qa_store, d_service, _ = build_runtime_services(settings=cfg)
        mcp = create_mcp_server(d_service, qa_store, cfg)
        mcp.run(transport=_TRANSPORT_STDIO)
        return

    app = create_app(settings=cfg)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
