"""retrieval_mcp 本地管理 HTTP 接口（健康检查、黄金错题本管理与热重载）。"""
from __future__ import annotations

import asyncio
import hmac
import logging
import time
from typing import Any, Callable
import uuid

from fastapi import APIRouter, Depends, Header, Query, Request, status
import numpy as np

from engine.retrieval.retrieval_mcp.config import (
    ADMIN_TOKEN_HEADER,
    DEFAULT_INDEX_NAMESPACE,
    LOOPBACK_HOSTS,
    RetrievalMCPSettings,
)
from engine.retrieval.retrieval_mcp.embed_executor import encode_on_embed_thread, load_model_on_embed_thread
from engine.retrieval.retrieval_mcp.eval_service import BaseEvalRetrievalService, EvalRetrievalService
from engine.retrieval.retrieval_mcp.exceptions import (
    ForbiddenInternalAccessError,
    GoldenQANotFoundError,
    StoreIOError,
    UnauthorizedAdminError,
)
from engine.retrieval.retrieval_mcp.interfaces import BaseGoldenQAStore, BaseParentStore, BaseRetrievalConfigStore
from engine.retrieval.retrieval_mcp.pg_vector_retriever import EMBED_ENCODE_LOCK
from engine.retrieval.retrieval_mcp.schemas import (
    EvalDocIndexResponse,
    EvalDocPreviewResponse,
    EvalNamespacesResponse,
    EvalRerankTestRequest,
    EvalRerankTestResponse,
    EvalSearchRequest,
    EvalSearchResponse,
    GoldenQACreateRequest,
    GoldenQAListResponse,
    GoldenQAPatchRequest,
    GoldenQARecord,
    GoldenQAStatus,
    HealthResponse,
    InternalEmbedRequest,
    InternalEmbedResponse,
    ReloadResponse,
    RetrievalConfigPayload,
)

logger = logging.getLogger(__name__)
_MS_PER_SECOND = 1000.0


def _count_docs(parents: dict[str, dict[str, Any]]) -> int:
    return len({str(node.get("doc_id")) for node in parents.values() if node.get("doc_id")})


def _resolve_embed_model_name(
    requested_model: str | None,
    settings: RetrievalMCPSettings,
    retrieval_config_store: BaseRetrievalConfigStore | None,
) -> str:
    if requested_model and requested_model.strip():
        return requested_model.strip()
    if retrieval_config_store is not None:
        return retrieval_config_store.get_config().embedding_model
    return settings.embedding_model


def _extract_retriever_health_stats(retriever: Any | None) -> dict[str, int]:
    if retriever is None:
        return {"loaded_revision": 0, "chunk_count": 0}
    if hasattr(retriever, "get_health_stats"):
        raw = retriever.get_health_stats()
        return {
            "loaded_revision": max(0, int(raw.get("loaded_revision", 0))),
            "chunk_count": int(raw.get("chunk_count", 0)),
        }
    return {
        "loaded_revision": max(0, int(getattr(retriever, "loaded_revision", 0))),
        "chunk_count": int(getattr(retriever, "chunk_count", 0)),
    }


def _ensure_loopback_request(request: Request) -> None:
    client_host = request.client.host if request.client is not None else ""
    if client_host not in LOOPBACK_HOSTS:
        raise ForbiddenInternalAccessError(client_host)


def _encode_texts_batch(embed_model: Any, texts: list[str]) -> tuple[list[list[float]], int]:
    if not texts:
        return [], 0
    with EMBED_ENCODE_LOCK:
        raw = encode_on_embed_thread(embed_model, texts, normalize_embeddings=True)
    arr = np.asarray(raw, dtype=np.float32)
    if arr.ndim == 1:
        arr = arr.reshape(1, -1)
    vectors = [[float(v) for v in row] for row in arr.tolist()]
    dim = int(arr.shape[1]) if arr.size else 0
    return vectors, dim


def _make_admin_guard(settings: RetrievalMCPSettings):
    async def verify_admin_token(
        x_admin_token: str | None = Header(default=None, alias=ADMIN_TOKEN_HEADER),
    ) -> None:
        expected = settings.admin_token
        if not expected:
            return
        provided = x_admin_token or ""
        if not hmac.compare_digest(provided, expected):
            raise UnauthorizedAdminError()

    return verify_admin_token


def _reload_all_sync(
    parent_store: BaseParentStore,
    golden_qa_store: BaseGoldenQAStore,
    retrieval_config_store: BaseRetrievalConfigStore | None,
    retriever: Any | None,
) -> tuple[int, int, int, int]:
    parent_store.reload()
    if retriever is not None and hasattr(retriever, "reload"):
        retriever.reload()
    golden_qa_store.reload()
    if retrieval_config_store is not None:
        retrieval_config_store.reload()
    parents = parent_store.get_all_parents()
    qa_summary = golden_qa_store.list_records(None, True)
    stats = _extract_retriever_health_stats(retriever)
    return _count_docs(parents), qa_summary.total, qa_summary.stale_count, stats["loaded_revision"]


def _register_health_and_reload(
    router: APIRouter,
    parent_store: BaseParentStore,
    golden_qa_store: BaseGoldenQAStore,
    settings: RetrievalMCPSettings,
    auth_deps: list[Any],
    retrieval_config_store: BaseRetrievalConfigStore | None = None,
    retriever: Any | None = None,
) -> None:
    @router.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        parents = await asyncio.to_thread(parent_store.get_all_parents)
        qa_summary = await asyncio.to_thread(golden_qa_store.list_records, None, False)
        active_model = await asyncio.to_thread(_resolve_embed_model_name, None, settings, retrieval_config_store)
        stats = await asyncio.to_thread(_extract_retriever_health_stats, retriever)
        backend_val = settings.vector_backend.value if settings.vector_backend is not None else "chroma"
        return HealthResponse(
            project_id=settings.project_id,
            pack_version=settings.pack_version,
            pack_hash=settings.pack_hash,
            environment=settings.environment,
            vector_backend=backend_val,
            embedding_model=active_model,
            loaded_revision=stats["loaded_revision"],
            doc_count=_count_docs(parents),
            chunk_count=stats["chunk_count"],
            golden_qa_total=qa_summary.total,
            golden_qa_active=qa_summary.active_count,
        )

    @router.post("/admin/reload", response_model=ReloadResponse, dependencies=auth_deps)
    async def reload_stores() -> ReloadResponse:
        req_id = uuid.uuid4().hex[:8]
        t0 = time.perf_counter()
        doc_count, qa_total, qa_stale, loaded_rev = await asyncio.to_thread(
            _reload_all_sync,
            parent_store,
            golden_qa_store,
            retrieval_config_store,
            retriever,
        )
        elapsed_ms = int(round((time.perf_counter() - t0) * _MS_PER_SECOND))
        logger.info("reload_stores request_id=%s loaded_rev=%d elapsed_ms=%d", req_id, loaded_rev, elapsed_ms)
        return ReloadResponse(
            reloaded=True,
            doc_count=doc_count,
            golden_qa_total=qa_total,
            golden_qa_stale=qa_stale,
            loaded_revision=loaded_rev,
        )


def _register_internal_embed_route(
    router: APIRouter,
    settings: RetrievalMCPSettings,
    retrieval_config_store: BaseRetrievalConfigStore | None,
    embed_model_loader: Callable[[str], Any] | None,
) -> None:
    @router.post("/internal/embed", response_model=InternalEmbedResponse)
    async def internal_embed(
        payload: InternalEmbedRequest,
        request: Request,
    ) -> InternalEmbedResponse:
        _ensure_loopback_request(request)
        if embed_model_loader is None:
            raise StoreIOError("未配置共享 Embedding 模型加载器")
        target_model = await asyncio.to_thread(
            _resolve_embed_model_name, payload.model, settings, retrieval_config_store
        )
        embed_model = await asyncio.to_thread(load_model_on_embed_thread, embed_model_loader, target_model)
        vectors, dim = await asyncio.to_thread(_encode_texts_batch, embed_model, payload.texts)
        return InternalEmbedResponse(vectors=vectors, model=target_model, dim=dim)


def _register_golden_qa_routes(
    router: APIRouter,
    golden_qa_store: BaseGoldenQAStore,
    auth_deps: list[Any],
) -> None:
    @router.get("/admin/golden-qa", response_model=GoldenQAListResponse, dependencies=auth_deps)
    async def list_golden_qa(
        status_filter: GoldenQAStatus | None = Query(default=None, alias="status"),
        refresh_staleness: bool = Query(default=True),
    ) -> GoldenQAListResponse:
        return await asyncio.to_thread(golden_qa_store.list_records, status_filter, refresh_staleness)

    @router.post(
        "/admin/golden-qa",
        response_model=GoldenQARecord,
        status_code=status.HTTP_201_CREATED,
        dependencies=auth_deps,
    )
    async def create_golden_qa(payload: GoldenQACreateRequest) -> GoldenQARecord:
        req_id = uuid.uuid4().hex[:8]
        t0 = time.perf_counter()
        record = await asyncio.to_thread(golden_qa_store.create_record, payload)
        elapsed_ms = int(round((time.perf_counter() - t0) * _MS_PER_SECOND))
        logger.info("create_golden_qa request_id=%s qa_id=%s elapsed_ms=%d", req_id, record.qa_id, elapsed_ms)
        return record

    @router.patch("/admin/golden-qa/{qa_id}", response_model=GoldenQARecord, dependencies=auth_deps)
    async def patch_golden_qa(qa_id: str, payload: GoldenQAPatchRequest) -> GoldenQARecord:
        req_id = uuid.uuid4().hex[:8]
        record = await asyncio.to_thread(golden_qa_store.patch_record, qa_id, payload)
        logger.info("patch_golden_qa request_id=%s qa_id=%s status=%s", req_id, qa_id, record.status.value)
        return record

    @router.delete("/admin/golden-qa/{qa_id}", dependencies=auth_deps)
    async def delete_golden_qa(qa_id: str) -> dict[str, Any]:
        deleted = await asyncio.to_thread(golden_qa_store.delete_record, qa_id)
        if not deleted:
            raise GoldenQANotFoundError(qa_id)
        logger.info("delete_golden_qa qa_id=%s", qa_id)
        return {"deleted": True, "qa_id": qa_id}


def _register_retrieval_config_routes(
    router: APIRouter,
    retrieval_config_store: BaseRetrievalConfigStore,
    auth_deps: list[Any],
) -> None:
    @router.get("/admin/retrieval-config", response_model=RetrievalConfigPayload, dependencies=auth_deps)
    async def get_retrieval_config() -> RetrievalConfigPayload:
        return await asyncio.to_thread(retrieval_config_store.get_config)

    @router.put("/admin/retrieval-config", response_model=RetrievalConfigPayload, dependencies=auth_deps)
    async def update_retrieval_config(payload: RetrievalConfigPayload) -> RetrievalConfigPayload:
        return await asyncio.to_thread(retrieval_config_store.update_config, payload)

    @router.post("/admin/retrieval-config/reset", response_model=RetrievalConfigPayload, dependencies=auth_deps)
    async def reset_retrieval_config() -> RetrievalConfigPayload:
        return await asyncio.to_thread(retrieval_config_store.reset_config)


def _register_eval_routes(
    router: APIRouter,
    eval_service: BaseEvalRetrievalService,
    auth_deps: list[Any],
) -> None:
    @router.get("/admin/eval/namespaces", response_model=EvalNamespacesResponse, dependencies=auth_deps)
    async def list_eval_namespaces() -> EvalNamespacesResponse:
        return await asyncio.to_thread(eval_service.list_namespaces)

    @router.get("/admin/eval/doc-index", response_model=EvalDocIndexResponse, dependencies=auth_deps)
    async def get_eval_doc_index(
        index_namespace: str = Query(default=DEFAULT_INDEX_NAMESPACE),
    ) -> EvalDocIndexResponse:
        return await asyncio.to_thread(eval_service.get_doc_index, index_namespace)

    @router.get("/admin/eval/doc-preview", response_model=EvalDocPreviewResponse, dependencies=auth_deps)
    async def get_eval_doc_preview(
        doc_id: str = Query(min_length=1),
        index_namespace: str = Query(default=DEFAULT_INDEX_NAMESPACE),
    ) -> EvalDocPreviewResponse:
        return await asyncio.to_thread(eval_service.get_doc_preview, doc_id, index_namespace)

    @router.post("/admin/eval/search", response_model=EvalSearchResponse, dependencies=auth_deps)
    async def eval_search(payload: EvalSearchRequest) -> EvalSearchResponse:
        req_id = uuid.uuid4().hex[:8]
        resp = await asyncio.to_thread(eval_service.eval_search, payload)
        logger.info(
            "eval_search request_id=%s ns=%s rev=%d hits=%d elapsed_ms=%d",
            req_id,
            resp.index_namespace,
            resp.revision,
            len(resp.hits),
            resp.elapsed_ms,
        )
        return resp

    @router.post("/admin/eval/rerank-test", response_model=EvalRerankTestResponse, dependencies=auth_deps)
    async def eval_rerank_test(payload: EvalRerankTestRequest) -> EvalRerankTestResponse:
        return await asyncio.to_thread(eval_service.test_rerank, payload)


def create_admin_router(
    parent_store: BaseParentStore,
    golden_qa_store: BaseGoldenQAStore,
    settings: RetrievalMCPSettings,
    retrieval_config_store: BaseRetrievalConfigStore | None = None,
    retriever: Any | None = None,
    embed_model_loader: Callable[[str], Any] | None = None,
    pg_pool: Any | None = None,
    eval_service: BaseEvalRetrievalService | None = None,
) -> APIRouter:
    """构建本地 Admin HTTP 路由（供 llm_app 审核台与健康探针调用）。"""
    router = APIRouter(tags=["retrieval-mcp-admin"])
    auth_deps = [Depends(_make_admin_guard(settings))]
    _register_health_and_reload(
        router,
        parent_store,
        golden_qa_store,
        settings,
        auth_deps,
        retrieval_config_store,
        retriever,
    )
    _register_internal_embed_route(router, settings, retrieval_config_store, embed_model_loader)
    _register_golden_qa_routes(router, golden_qa_store, auth_deps)
    if retrieval_config_store is not None:
        _register_retrieval_config_routes(router, retrieval_config_store, auth_deps)
    active_eval_svc = eval_service or EvalRetrievalService(
        parent_store=parent_store,
        settings=settings,
        retrieval_config_store=retrieval_config_store,
        retriever=retriever,
        pg_pool=pg_pool,
    )
    _register_eval_routes(router, active_eval_svc, auth_deps)
    return router
