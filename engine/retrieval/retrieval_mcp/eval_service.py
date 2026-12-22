"""retrieval_mcp 离线评测实验室只读服务（命名空间查询、文档路径索引、无持久化参数调优检索）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
import inspect
import logging
import time
from typing import Any

from engine.retrieval.rag_core import RetrievalConfig
from engine.retrieval.rag_core.constants import MS_PER_SECOND, SCORE_DECIMALS
from engine.retrieval.rag_core.expander import expand_hits_structured
from engine.retrieval.rag_core.reranker import create_reranker
from engine.retrieval.retrieval_mcp.config import DEFAULT_INDEX_NAMESPACE, RetrievalMCPSettings
from engine.retrieval.retrieval_mcp.exceptions import IndexNamespaceNotFoundError, StoreIOError
from engine.retrieval.retrieval_mcp.interfaces import BaseParentStore, BaseRetrievalConfigStore
from engine.retrieval.retrieval_mcp.retrieval_config_store import default_retrieval_config_payload
from engine.retrieval.retrieval_mcp.schemas import (
    EvalChildChunkItem,
    EvalDocIndexResponse,
    EvalDocPreviewResponse,
    EvalEvidenceItem,
    EvalNamespacesResponse,
    EvalParentChunkItem,
    EvalRerankTestRequest,
    EvalRerankTestResponse,
    EvalSearchHit,
    EvalSearchRequest,
    EvalSearchResponse,
    EvalStageMs,
    NamespaceInfo,
)

_RERANK_TEST_QUERY = "玩家主城升级需要什么资源？"
_RERANK_TEST_DOCS = [
    "主城升级消耗粮食、木材与石料，并受官府等级前置条件限制。",
    "游戏每周五晚间开启跨服竞技场积分结算。",
]

logger = logging.getLogger(__name__)

_SQL_LIST_NAMESPACES = """
SELECT k.index_namespace,
       k.embedding_model,
       k.revision,
       COALESCE(c.chunk_count, 0) AS chunk_count,
       COALESCE(c.doc_count, 0) AS doc_count
FROM kb_state k
LEFT JOIN (
    SELECT index_namespace,
           COUNT(*) AS chunk_count,
           COUNT(DISTINCT doc_id) AS doc_count
    FROM child_chunks
    GROUP BY index_namespace
) c ON k.index_namespace = c.index_namespace
ORDER BY (k.index_namespace = %s) DESC, k.index_namespace ASC
"""

_SQL_SELECT_KB_META = """
SELECT embedding_model, revision
FROM kb_state
WHERE index_namespace = %s
"""

_SQL_SELECT_NS_DOC_HEADINGS = """
SELECT DISTINCT doc_id, heading_path
FROM child_chunks
WHERE index_namespace = %s
ORDER BY doc_id ASC, heading_path ASC
"""

_SQL_SELECT_DOC_CHILDREN = """
SELECT chunk_id, parent_id, chunk_index, heading_path, content, metadata
FROM child_chunks
WHERE index_namespace = %s AND doc_id = %s
ORDER BY chunk_index ASC
"""


def _accepts_kwarg(fn: Any, kwarg: str) -> bool:
    try:
        return kwarg in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def _build_hit_item(hit: dict[str, Any]) -> EvalSearchHit:
    meta = dict(hit.get("meta") or {})
    raw_sections = meta.get("section_ids")
    section_ids = [str(s) for s in raw_sections] if isinstance(raw_sections, list) else []
    return EvalSearchHit(
        chunk_id=str(hit.get("id", "")),
        doc_id=str(meta.get("doc_id", "")),
        parent_id=str(meta.get("parent_id", "")),
        heading_path=str(meta.get("heading_path", "")),
        section_ids=section_ids,
        score=round(float(hit.get("sim", 0.0)), SCORE_DECIMALS),
        text=str(hit.get("text", "")),
        meta=meta,
    )


class BaseEvalRetrievalService(ABC):
    """离线评测只读查询与参数调优检索抽象基类。"""

    @abstractmethod
    def list_namespaces(self) -> EvalNamespacesResponse:
        """列出所有已注册命名空间及其模型、revision 与文档/切片规模。"""

    @abstractmethod
    def get_doc_index(self, index_namespace: str) -> EvalDocIndexResponse:
        """返回指定命名空间的文档列表与每个文档的合法 heading_path 集合。"""

    @abstractmethod
    def eval_search(self, payload: EvalSearchRequest) -> EvalSearchResponse:
        """按临时参数覆写执行只读评测检索（不持久化配置，不修改 prod 状态）。"""

    def test_rerank(self, payload: EvalRerankTestRequest) -> EvalRerankTestResponse:
        """测试当前精排配置连通性与打分耗时。"""
        raise StoreIOError("当前评测服务未实现精排连通性测试")

    def get_doc_preview(self, doc_id: str, index_namespace: str) -> EvalDocPreviewResponse:
        """返回指定文档的父级章节与子切片预览树。"""
        raise StoreIOError("当前评测服务未实现文档父子块预览")


class EvalRetrievalService(BaseEvalRetrievalService):
    """评测实验室后端检索服务实现（支持 PG 多命名空间与本地单命名空间）。"""

    def __init__(
        self,
        parent_store: BaseParentStore,
        settings: RetrievalMCPSettings,
        retrieval_config_store: BaseRetrievalConfigStore | None = None,
        retriever: Any | None = None,
        pg_pool: Any | None = None,
    ) -> None:
        self._parent_store = parent_store
        self._settings = settings
        self._config_store = retrieval_config_store
        self._retriever = retriever
        self._pool = pg_pool

    def _active_default_model(self) -> str:
        if self._config_store is not None:
            return self._config_store.get_config().embedding_model
        return self._settings.embedding_model

    def _fetch_kb_meta(self, index_namespace: str) -> tuple[str, int]:
        if self._pool is None:
            if index_namespace != self._settings.index_namespace:
                raise IndexNamespaceNotFoundError(index_namespace)
            rev = max(0, int(getattr(self._retriever, "loaded_revision", 0))) if self._retriever else 0
            return self._active_default_model(), rev

        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_KB_META, (index_namespace,))
                    row = cur.fetchone()
        except Exception as exc:
            raise StoreIOError(f"查询 kb_state 元信息失败 ns={index_namespace}: {exc}") from exc
        if row is None:
            raise IndexNamespaceNotFoundError(index_namespace)
        return str(row[0]).strip(), int(row[1])

    def list_namespaces(self) -> EvalNamespacesResponse:
        if self._pool is None:
            parents = self._parent_store.get_all_parents()
            doc_count = len({str(n.get("doc_id")) for n in parents.values() if n.get("doc_id")})
            chunk_count = int(getattr(self._retriever, "chunk_count", 0)) if self._retriever else 0
            rev = max(0, int(getattr(self._retriever, "loaded_revision", 0))) if self._retriever else 0
            return EvalNamespacesResponse(
                namespaces=[
                    NamespaceInfo(
                        index_namespace=self._settings.index_namespace,
                        embedding_model=self._active_default_model(),
                        revision=rev,
                        chunk_count=chunk_count,
                        doc_count=doc_count,
                    )
                ]
            )

        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_LIST_NAMESPACES, (DEFAULT_INDEX_NAMESPACE,))
                    rows = cur.fetchall()
        except Exception as exc:
            raise StoreIOError(f"查询命名空间列表失败: {exc}") from exc

        items = [
            NamespaceInfo(
                index_namespace=str(r[0]),
                embedding_model=str(r[1]),
                revision=int(r[2]),
                chunk_count=int(r[3]),
                doc_count=int(r[4]),
            )
            for r in rows
        ]
        return EvalNamespacesResponse(namespaces=items)

    def get_doc_index(self, index_namespace: str) -> EvalDocIndexResponse:
        ns = index_namespace.strip() or self._settings.index_namespace
        self._fetch_kb_meta(ns)
        if self._pool is not None and ns != self._settings.index_namespace:
            return self._doc_index_from_chunks(ns)
        return self._doc_index_from_parents(ns)

    def _doc_index_from_parents(self, ns: str) -> EvalDocIndexResponse:
        parents = self._parent_store.get_all_parents()
        paths_by_doc: dict[str, set[str]] = {}
        for node in parents.values():
            doc_id = str(node.get("doc_id") or "")
            if not doc_id:
                continue
            bucket = paths_by_doc.setdefault(doc_id, set())
            hp = str(node.get("heading_path") or "").strip()
            if hp:
                bucket.add(hp)
        docs = sorted(paths_by_doc.keys())
        return EvalDocIndexResponse(
            index_namespace=ns,
            docs=docs,
            heading_paths_by_doc={d: sorted(paths_by_doc[d]) for d in docs},
        )

    def _doc_index_from_chunks(self, ns: str) -> EvalDocIndexResponse:
        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_NS_DOC_HEADINGS, (ns,))
                    rows = cur.fetchall()
        except Exception as exc:
            raise StoreIOError(f"查询命名空间文档索引失败 ns={ns}: {exc}") from exc

        paths_by_doc: dict[str, list[str]] = {}
        for doc_id, hp in rows:
            did = str(doc_id)
            bucket = paths_by_doc.setdefault(did, [])
            hp_str = str(hp or "").strip()
            if hp_str and hp_str not in bucket:
                bucket.append(hp_str)
        docs = sorted(paths_by_doc.keys())
        return EvalDocIndexResponse(
            index_namespace=ns,
            docs=docs,
            heading_paths_by_doc={d: paths_by_doc[d] for d in docs},
        )

    def _build_override_config(
        self,
        payload: EvalSearchRequest,
        embedding_model: str,
    ) -> RetrievalConfig:
        base = (
            self._config_store.get_config()
            if self._config_store is not None
            else default_retrieval_config_payload(self._settings.refusal_top1_threshold)
        )
        overrides = payload.config_override.model_dump(exclude_none=True)
        if payload.top_k is not None:
            overrides["top_k"] = payload.top_k
        overrides["embedding_model"] = embedding_model
        merged = base.model_copy(update=overrides)
        cfg_dict = merged.model_dump(exclude={"refusal_top1_threshold", "updated_at"})
        return RetrievalConfig.from_dict(cfg_dict)

    def eval_search(self, payload: EvalSearchRequest) -> EvalSearchResponse:
        if self._retriever is None:
            raise StoreIOError("未配置检索器，无法执行评测检索")
        ns = payload.index_namespace.strip() or self._settings.index_namespace
        embedding_model, revision = self._fetch_kb_meta(ns)
        cfg = self._build_override_config(payload, embedding_model)

        t0 = time.perf_counter()
        if hasattr(self._retriever, "eval_retrieve"):
            out = self._retriever.eval_retrieve(payload.query, cfg, return_k=cfg.top_k, index_namespace=ns)
        elif hasattr(self._retriever, "retrieve"):
            kwargs: dict[str, Any] = {"return_k": cfg.top_k}
            if _accepts_kwarg(self._retriever.retrieve, "index_namespace"):
                kwargs["index_namespace"] = ns
            out = self._retriever.retrieve(payload.query, cfg, **kwargs)
        else:
            return self._fallback_structured(payload, cfg, ns, embedding_model, revision, t0)

        elapsed_ms = int(round((time.perf_counter() - t0) * MS_PER_SECOND))
        structured = expand_hits_structured(
            out.get("primary_hits", []),
            out.get("mode", "none"),
            out.get("parents", {}),
            cfg.budget,
        )
        evidence = [
            EvalEvidenceItem(
                parent_id=str(item.get("parent_id", "")),
                doc_id=str(item.get("doc_id", "")),
                heading_path=str(item.get("heading_path", "")),
                char_len=len(str(item.get("expanded_text", ""))),
            )
            for item in structured
        ]
        stage_raw = out.get("stage_ms") or {}
        return EvalSearchResponse(
            hits=[_build_hit_item(h) for h in out.get("hits", [])],
            expanded_heading_paths=[e.heading_path for e in evidence],
            evidence=evidence,
            stage_ms=EvalStageMs(**{k: int(stage_raw.get(k, 0)) for k in ("dense", "bm25", "fuse", "rerank", "expand")}),
            elapsed_ms=elapsed_ms,
            embedding_model=embedding_model,
            index_namespace=ns,
            revision=int(out.get("revision", revision)),
            expand_mode=str(out.get("mode", "none")),
        )

    def test_rerank(self, payload: EvalRerankTestRequest) -> EvalRerankTestResponse:
        base = (
            self._config_store.get_config()
            if self._config_store is not None
            else default_retrieval_config_payload(self._settings.refusal_top1_threshold)
        )
        merged = base.model_copy(
            update={
                "enable_rerank": True,
                "rerank_mode": payload.rerank_mode,
                "rerank_api_provider": payload.rerank_api_provider,
                "rerank_api_url": payload.rerank_api_url,
                "rerank_model": payload.rerank_model,
                "rerank_api_timeout": payload.rerank_api_timeout,
            }
        )
        cfg_dict = merged.model_dump(exclude={"refusal_top1_threshold", "updated_at"})
        cfg_dict["rerank_api_key"] = payload.rerank_api_key
        cfg = RetrievalConfig.from_dict(cfg_dict)
        registry = getattr(self._retriever, "registry", None)
        t0 = time.perf_counter()
        try:
            scores = create_reranker(cfg, registry).score(_RERANK_TEST_QUERY, list(_RERANK_TEST_DOCS))
        except Exception as exc:
            raise StoreIOError(f"精排测试失败: {exc}") from exc
        elapsed_ms = int(round((time.perf_counter() - t0) * MS_PER_SECOND))
        return EvalRerankTestResponse(
            ok=True,
            mode=payload.rerank_mode,
            model=payload.rerank_model,
            scores=[round(float(s), SCORE_DECIMALS) for s in scores],
            elapsed_ms=elapsed_ms,
        )

    def _fallback_structured(
        self,
        payload: EvalSearchRequest,
        cfg: RetrievalConfig,
        ns: str,
        embedding_model: str,
        revision: int,
        t0: float,
    ) -> EvalSearchResponse:
        raw = self._retriever.retrieve_structured(payload.query, cfg)
        elapsed_ms = int(round((time.perf_counter() - t0) * MS_PER_SECOND))
        chunks = raw.get("chunks", [])
        hits = [
            EvalSearchHit(
                chunk_id=str(c.get("parent_id", "")),
                doc_id=str(c.get("doc_id", "")),
                parent_id=str(c.get("parent_id", "")),
                heading_path=str(c.get("heading_path", "")),
                score=float(c.get("score", 0.0)),
                text=str(c.get("expanded_text", "")),
            )
            for c in chunks
        ]
        evidence = [
            EvalEvidenceItem(
                parent_id=str(c.get("parent_id", "")),
                doc_id=str(c.get("doc_id", "")),
                heading_path=str(c.get("heading_path", "")),
                char_len=len(str(c.get("expanded_text", ""))),
            )
            for c in chunks
        ]
        return EvalSearchResponse(
            hits=hits,
            expanded_heading_paths=[e.heading_path for e in evidence],
            evidence=evidence,
            elapsed_ms=elapsed_ms,
            embedding_model=embedding_model,
            index_namespace=ns,
            revision=revision,
            expand_mode=str(raw.get("expand_mode", "none")),
        )

    def _fetch_doc_children(self, ns: str, doc_id: str) -> dict[str, list[EvalChildChunkItem]]:
        if self._pool is None:
            return {}
        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_DOC_CHILDREN, (ns, doc_id))
                    rows = cur.fetchall()
        except Exception as exc:
            raise StoreIOError(f"查询文档子切片失败 doc_id={doc_id}: {exc}") from exc
        grouped: dict[str, list[EvalChildChunkItem]] = {}
        seen_pairs: set[tuple[str, str]] = set()
        for chunk_id, parent_id, chunk_index, heading_path, content, metadata in rows:
            text = str(content or "")
            item = EvalChildChunkItem(
                chunk_id=str(chunk_id),
                parent_id=str(parent_id or ""),
                chunk_index=int(chunk_index or 0),
                heading_path=str(heading_path or ""),
                char_len=len(text),
                content=text,
            )
            meta = metadata if isinstance(metadata, dict) else {}
            targets = [str(s) for s in (meta.get("section_ids") or []) if str(s)]
            if item.parent_id and item.parent_id not in targets:
                targets.append(item.parent_id)
            if not targets and item.heading_path:
                targets.append(item.heading_path)
            for key in targets:
                if (key, item.chunk_id) not in seen_pairs:
                    seen_pairs.add((key, item.chunk_id))
                    grouped.setdefault(key, []).append(item)
        return grouped

    def get_doc_preview(self, doc_id: str, index_namespace: str) -> EvalDocPreviewResponse:
        ns = index_namespace.strip() or self._settings.index_namespace
        self._fetch_kb_meta(ns)
        children_map = self._fetch_doc_children(ns, doc_id)
        all_parents = self._parent_store.get_all_parents()
        items: list[EvalParentChunkItem] = []
        for pid, node in all_parents.items():
            if str(node.get("doc_id") or "") != doc_id:
                continue
            level = int(node.get("level", 1) or 1)
            if level == 0 or str(pid).endswith("::__doc__"):
                continue
            hp = str(node.get("heading_path") or "").strip()
            text = str(node.get("text") or node.get("content") or "")
            children = children_map.get(str(pid)) or children_map.get(hp) or []
            items.append(
                EvalParentChunkItem(
                    parent_id=str(pid),
                    level=level,
                    heading_path=hp,
                    char_len=int(node.get("char_len") or len(text)),
                    content=text,
                    children=children,
                )
            )
        return EvalDocPreviewResponse(doc_id=doc_id, index_namespace=ns, parents=items)
