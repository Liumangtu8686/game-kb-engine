"""验收测试夹具：在同一进程内搭建 local / postgres 两套完整服务，并通过真实 HTTP 路由访问。

做法：
- retrieval_mcp 与 llm_app 都用项目自身的工厂与存储类构建，接口调用走 FastAPI 路由（进程内转发，不开端口）。
- 不加载向量模型、不启动子进程、不连接真实 MCP 端点；只替换“检索器”为占位对象。
- local 模式的数据目录使用测试数据的临时副本，写操作不会污染 fixtures/ 目录。
"""
from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
import logging
from pathlib import Path
import shutil
import tempfile
from typing import Any

import httpx

from _common import BASE_DIR, FIXTURES_DIR

ADMIN_TOKEN = "acceptance-token"
LLM_BASE_URL = "http://llm-app.test"
MCP_BASE_URL = "http://retrieval-mcp.test"


class _NoRetriever:
    """占位检索器：验收只测存储与接口，不触发向量检索。"""

    registry: Any = None


class _FakeEmbedModel:
    """固定输出的假向量模型：本地模式新增错题时会为问题计算向量，验收不关心向量质量。"""

    _DIM = 8

    def encode(self, texts: list[str], **_kwargs: Any) -> Any:
        import numpy as np

        return np.full((len(texts), self._DIM), self._DIM**-0.5, dtype=np.float32)


def _embed_loader() -> Any:
    return _FakeEmbedModel()


def _retrieval_settings(backend: str, dsn: str):
    from engine.retrieval.retrieval_mcp.config import RetrievalMCPSettings

    return RetrievalMCPSettings(
        STORAGE_BACKEND=backend,
        DATABASE_URL=dsn if backend == "postgres" else "",
        RETRIEVAL_MCP_ADMIN_TOKEN=ADMIN_TOKEN,
    )


def _build_retrieval_app(backend: str, dsn: str, local_root: Path) -> tuple[Any, Any]:
    """构建 retrieval_mcp Admin 应用；返回 (app, 需要手动关闭的连接池或 None)。"""
    from fastapi import FastAPI
    from engine.retrieval.retrieval_mcp.admin_api import create_admin_router

    cfg = _retrieval_settings(backend, dsn)
    pool = None
    if backend == "postgres":
        from engine.retrieval.retrieval_mcp.pg_golden_qa_store import PostgresGoldenQAStore
        from engine.retrieval.retrieval_mcp.pg_parent_store import PostgresParentStore
        from engine.retrieval.retrieval_mcp.pg_pool import ReadOnlyPGPool
        from engine.retrieval.retrieval_mcp.pg_retrieval_config_store import PostgresRetrievalConfigStore

        pool = ReadOnlyPGPool(dsn=dsn, min_size=1, max_size=4, connect_timeout=5)
        parent_store = PostgresParentStore(pg_pool=pool)
        config_store = PostgresRetrievalConfigStore(
            pg_pool=pool, default_refusal_threshold=cfg.refusal_top1_threshold
        )
        qa_store = PostgresGoldenQAStore(
            pg_pool=pool, parent_store=parent_store, embed_model_loader=_embed_loader
        )
    else:
        from engine.retrieval.retrieval_mcp.golden_qa_store import LocalGoldenQAStore
        from engine.retrieval.retrieval_mcp.parent_store import LocalParentStore
        from engine.retrieval.retrieval_mcp.retrieval_config_store import LocalRetrievalConfigStore

        parent_store = LocalParentStore(parents_path=BASE_DIR / "parents.json")
        config_store = LocalRetrievalConfigStore(
            config_path=local_root / "data_store" / "retrieval_config.json",
            default_refusal_threshold=cfg.refusal_top1_threshold,
        )
        qa_store = LocalGoldenQAStore(
            golden_qa_path=local_root / "data_store" / "golden_qa.jsonl",
            parent_store=parent_store,
            embed_model_loader=_embed_loader,
        )
    app = FastAPI(title="retrieval_mcp-acceptance")
    app.include_router(create_admin_router(parent_store, qa_store, cfg, config_store))
    return app, pool


def _build_llm_app(backend: str, dsn: str, mcp_app: Any, local_root: Path) -> tuple[Any, httpx.AsyncClient]:
    """构建 llm_app 应用；返回 (app, 指向进程内 retrieval_mcp 的 HTTP 客户端)。"""
    from engine.config import LLMAppSettings
    from apps.workbench.main import create_app
    from engine.mcp_client.registry import MCPRegistry

    kwargs: dict[str, Any] = {
        "STORAGE_BACKEND": backend,
        "DATABASE_URL": dsn if backend == "postgres" else "",
        "RETRIEVAL_MCP_ADMIN_TOKEN": ADMIN_TOKEN,
    }
    if backend == "local":
        kwargs["eval_e2e_runs_dir"] = local_root / "llm_app" / "eval_e2e_runs"
        kwargs["badcases_path"] = local_root / "data_store" / "badcases.jsonl"
    http_client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mcp_app), base_url=MCP_BASE_URL, timeout=10.0
    )
    app = create_app(settings=LLMAppSettings(**kwargs), mcp_registry=MCPRegistry(clients={}), http_client=http_client)
    return app, http_client


@dataclass
class Stack:
    """一套运行中的服务及其访问客户端。"""

    backend: str
    client: httpx.AsyncClient
    pool: Any = None
    log_records: list[logging.LogRecord] = field(default_factory=list)


class _LogCapture(logging.Handler):
    """收集指定 logger 的 WARNING 及以上日志。"""

    def __init__(self, bucket: list[logging.LogRecord]) -> None:
        super().__init__(level=logging.WARNING)
        self._bucket = bucket

    def emit(self, record: logging.LogRecord) -> None:
        self._bucket.append(record)


@contextlib.contextmanager
def local_data_copy():
    """把 fixtures 复制到临时目录，供 local 模式读写；退出时删除临时目录。"""
    tmp = Path(tempfile.mkdtemp(prefix="pg_accpt_"))
    try:
        shutil.copytree(FIXTURES_DIR, tmp, dirs_exist_ok=True)
        yield tmp
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@contextlib.asynccontextmanager
async def open_stack(backend: str, dsn: str, local_root: Path | None = None) -> AsyncIterator[Stack]:
    """启动一套服务（含 llm_app 生命周期：连接池打开与关闭），并提供 HTTP 客户端。"""
    root = local_root or FIXTURES_DIR
    mcp_app, pool = _build_retrieval_app(backend, dsn, root)
    app, http_client = _build_llm_app(backend, dsn, mcp_app, root)
    records: list[logging.LogRecord] = []
    capture = _LogCapture(records)
    watchers = ["apps.workbench", "engine", "psycopg", "psycopg_pool"]
    for name in watchers:
        logging.getLogger(name).addHandler(capture)
    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url=LLM_BASE_URL, timeout=30.0) as client:
                yield Stack(backend=backend, client=client, pool=pool, log_records=records)
    finally:
        for name in watchers:
            logging.getLogger(name).removeHandler(capture)
        await http_client.aclose()
        if pool is not None:
            pool.close()
