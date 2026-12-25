"""基于 PostgreSQL pgvector 与 search_text BM25 的双缓冲混合检索实现。"""
from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import threading
import time
from typing import Any, Callable

import numpy as np

from engine.retrieval.rag_core.bm25_engine import BM25Engine
from engine.retrieval.rag_core.config import RetrievalConfig
from engine.retrieval.rag_core.constants import (
    DEFAULT_EXPAND_MODE,
    MS_PER_SECOND,
    PRODUCTION_REFUSAL_TOP1_THRESHOLD,
    SCORE_DECIMALS,
)
from engine.retrieval.rag_core.exceptions import InvalidConfigError, RerankAPIError
from engine.retrieval.rag_core.expander import decide_expand, expand_hits_structured, expand_hits_with_budget
from engine.retrieval.rag_core.index_store import RuntimeRegistry
from engine.retrieval.rag_core.ranking import diversify_candidates, fuse_candidates
from engine.retrieval.rag_core.reranker import create_reranker, describe_rerank_failure
from engine.retrieval.retrieval_mcp.config import (
    DEFAULT_INDEX_NAMESPACE,
    DOC_PARENT_SUFFIX,
    UNLOADED_REVISION,
)
from engine.retrieval.retrieval_mcp.embed_executor import encode_on_embed_thread, load_model_on_embed_thread
from engine.retrieval.retrieval_mcp.exceptions import (
    EmbeddingModelMismatchError,
    IndexNamespaceNotFoundError,
    StoreIOError,
)
from engine.retrieval.retrieval_mcp.interfaces import BaseDenseRetriever, BaseParentStore

logger = logging.getLogger(__name__)
EMBED_ENCODE_LOCK = threading.Lock()

_SQL_SELECT_KB_MODEL = "SELECT embedding_model FROM kb_state WHERE index_namespace = %s"
_SQL_SELECT_KB_REVISION = "SELECT revision FROM kb_state WHERE index_namespace = %s"
_SQL_DENSE_SEARCH = (
    "SELECT chunk_id, doc_id, parent_id, chunk_index, heading_path, "
    "content, content_hash, metadata, 1.0 - (embedding <=> CAST(%s AS vector)) AS dense_sim "
    "FROM child_chunks WHERE index_namespace = %s "
    "ORDER BY embedding <=> CAST(%s AS vector) LIMIT %s"
)
_SQL_BM25_CORPUS = (
    "SELECT chunk_id, doc_id, parent_id, chunk_index, heading_path, "
    "content, search_text, content_hash, metadata "
    "FROM child_chunks WHERE index_namespace = %s ORDER BY doc_id, chunk_index"
)
_MODE_TO_META_KEY: dict[str, str] = {"section": "parent_id", "chapter": "chapter_id", "doc": "doc_parent_id"}


def _parse_metadata(raw_metadata: Any) -> dict[str, Any]:
    if isinstance(raw_metadata, dict):
        return dict(raw_metadata)
    if isinstance(raw_metadata, str) and raw_metadata.strip():
        try:
            parsed = json.loads(raw_metadata)
            return dict(parsed) if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _build_chunk_meta(
    doc_id: str,
    parent_id: str,
    chunk_index: int,
    heading_path: str,
    content_hash: str,
    raw_metadata: Any,
) -> dict[str, Any]:
    meta = _parse_metadata(raw_metadata)
    meta["doc_id"] = str(meta.get("doc_id") or doc_id)
    meta["parent_id"] = str(meta.get("parent_id") or parent_id)
    meta["chunk_index"] = int(meta.get("chunk_index", chunk_index))
    meta["heading_path"] = str(meta.get("heading_path") or heading_path)
    meta["content_hash"] = str(meta.get("content_hash") or content_hash)
    meta.setdefault("doc_parent_id", f"{doc_id}{DOC_PARENT_SUFFIX}")
    return meta


def _encode_query_vector_literal(embed_model: Any, query: str) -> str:
    with EMBED_ENCODE_LOCK:
        raw = encode_on_embed_thread(embed_model, query, normalize_embeddings=True)
    vec = np.asarray(raw, dtype=np.float32).reshape(-1)
    return json.dumps([float(v) for v in vec.tolist()])


def _normalize_parent_node(pid: str, raw_node: dict[str, Any]) -> dict[str, Any]:
    text = str(raw_node.get("text", ""))
    return {
        **raw_node,
        "parent_id": str(raw_node.get("parent_id") or pid),
        "heading_path": str(raw_node.get("heading_path", "")),
        "text": text,
        "char_len": int(raw_node.get("char_len", len(text))),
    }


def _format_rerank_doc_text(candidate: dict[str, Any]) -> str:
    meta = candidate.get("meta") or {}
    base = f"[{meta.get('heading_path', '')}]\n{candidate.get('text', '')}"
    raw_aliases = meta.get("aliases")
    if isinstance(raw_aliases, list):
        cleaned = [str(a).strip() for a in raw_aliases if str(a).strip()]
        if cleaned:
            return f"{base}\n别名: {', '.join(cleaned)}"
    return base


def _maybe_fetch_parent(
    pid: str,
    base_parents: dict[str, dict[str, Any]],
    resolved: dict[str, dict[str, Any]] | None,
    tried_ids: set[str],
    parent_store: BaseParentStore,
) -> dict[str, dict[str, Any]] | None:
    active_map = resolved if resolved is not None else base_parents
    if not pid or pid in active_map or pid in tried_ids:
        return resolved
    tried_ids.add(pid)
    fetched = parent_store.get_parent_by_id(pid)
    if fetched is None:
        return resolved
    target = resolved if resolved is not None else dict(base_parents)
    target[pid] = _normalize_parent_node(pid, fetched)
    return target


def _resolve_missing_parents(
    primary_hits: list[dict[str, Any]],
    mode: str,
    parents: dict[str, dict[str, Any]],
    parent_store: BaseParentStore,
) -> dict[str, dict[str, Any]]:
    """父块展开前补齐瞬时缺失父节点（单请求内每个缺失 parent_id 仅回源查询一次）。"""
    tried_ids: set[str] = set()
    resolved: dict[str, dict[str, Any]] | None = None
    meta_key = _MODE_TO_META_KEY.get(mode)
    for hit in primary_hits:
        meta = hit.get("meta") or {}
        if meta_key is not None:
            pid = str(meta.get(meta_key) or meta.get("parent_id") or hit.get("id", ""))
            resolved = _maybe_fetch_parent(pid, parents, resolved, tried_ids, parent_store)
        doc_id = str(meta.get("doc_id") or "")
        if doc_id and not meta.get("doc_hash"):
            doc_pid = f"{doc_id}{DOC_PARENT_SUFFIX}"
            resolved = _maybe_fetch_parent(doc_pid, parents, resolved, tried_ids, parent_store)
    return resolved if resolved is not None else parents


@dataclass(frozen=True)
class _NamespaceSnapshot:
    """单命名空间不可变双缓冲检索快照（保证并发检索期间引用原子一致）。"""

    revision: int
    parents: dict[str, dict[str, Any]]
    bm25: BM25Engine
    has_corpus: bool
    chunk_count: int


class PgVectorDenseRetriever(BaseDenseRetriever):
    """基于 PostgreSQL pgvector child_chunks 的稠密检索器（含 kb_state 模型一致性校验）。"""

    def __init__(
        self,
        pg_pool: Any,
        embed_model_loader: Callable[[str], Any] | None = None,
        embed_model: Any | None = None,
        default_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> None:
        if embed_model is None and embed_model_loader is None:
            raise ValueError("必须提供 embed_model 或 embed_model_loader")
        self._pool = pg_pool
        self._embed_model = embed_model
        self._embed_model_loader = embed_model_loader
        self._default_namespace = default_namespace

    def _get_embed_model(self, model_name: str) -> Any:
        if self._embed_model is not None:
            return self._embed_model
        assert self._embed_model_loader is not None
        return load_model_on_embed_thread(self._embed_model_loader, model_name)

    def _validate_namespace_model(self, index_namespace: str, requested_model: str) -> None:
        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_KB_MODEL, (index_namespace,))
                    row = cur.fetchone()
        except Exception as exc:
            raise StoreIOError(f"查询 kb_state 模型配置失败 ns={index_namespace}: {exc}") from exc

        if row is None:
            raise IndexNamespaceNotFoundError(index_namespace)
        expected_model = str(row[0]).strip()
        if expected_model != requested_model.strip():
            raise EmbeddingModelMismatchError(index_namespace=index_namespace, expected_model=expected_model, requested_model=requested_model)

    def dense_search(
        self,
        query: str,
        cfg: RetrievalConfig,
        final_k: int,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> list[dict[str, Any]]:
        """校验命名空间索引模型一致性并执行 pgvector 余弦相似度检索。"""
        ns = index_namespace or self._default_namespace
        self._validate_namespace_model(ns, cfg.embedding_model)
        model = self._get_embed_model(cfg.embedding_model)
        vec_literal = _encode_query_vector_literal(model, query)
        fetch_n = max(cfg.dense_top_n, final_k)

        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_DENSE_SEARCH, (vec_literal, ns, vec_literal, fetch_n))
                    rows = cur.fetchall()
        except Exception as exc:
            raise StoreIOError(f"pgvector 检索 child_chunks 失败 ns={ns}: {exc}") from exc

        results: list[dict[str, Any]] = []
        for cid, did, pid, cidx, hpath, content, chash, raw_meta, dense_sim in rows:
            meta = _build_chunk_meta(str(did), str(pid), int(cidx), str(hpath), str(chash), raw_meta)
            results.append({"id": str(cid), "dense_sim": float(dense_sim), "meta": meta, "text": str(content)})
        return results


class PgVectorHybridRetriever:
    """兼容 HybridRetriever 输出契约的 pgvector + search_text BM25 混合检索器。"""

    def __init__(
        self,
        pg_pool: Any,
        parent_store: BaseParentStore,
        dense_retriever: BaseDenseRetriever | None = None,
        embed_model: Any | None = None,
        embed_model_loader: Callable[[str], Any] | None = None,
        registry: Any | None = None,
        default_namespace: str = DEFAULT_INDEX_NAMESPACE,
        bm25_terms: tuple[str, ...] = (),
        bm25_data_dir: Any | None = None,
    ) -> None:
        self._pool = pg_pool
        self._parent_store = parent_store
        self.registry = registry or RuntimeRegistry()
        self._default_namespace = default_namespace
        self._bm25_terms = bm25_terms
        self._bm25_data_dir = bm25_data_dir
        self._dense_retriever = dense_retriever or PgVectorDenseRetriever(
            pg_pool=pg_pool,
            embed_model=embed_model,
            embed_model_loader=embed_model_loader or self.registry.get_embed_model,
            default_namespace=default_namespace,
        )
        self._reload_lock = threading.Lock()
        self._loaded_revision: int = UNLOADED_REVISION
        self._chunk_count: int = 0
        self._snapshots: dict[str, _NamespaceSnapshot] = {}

    @property
    def loaded_revision(self) -> int:
        return self._loaded_revision

    @property
    def chunk_count(self) -> int:
        return self._chunk_count

    def get_health_stats(self) -> dict[str, int]:
        """返回当前默认命名空间的已加载 revision 与子块数量。"""
        return {"loaded_revision": max(0, self._loaded_revision), "chunk_count": self._chunk_count}

    def _fetch_revision(self, index_namespace: str) -> int:
        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_SELECT_KB_REVISION, (index_namespace,))
                    row = cur.fetchone()
        except Exception as exc:
            raise StoreIOError(f"查询 kb_state.revision 失败 ns={index_namespace}: {exc}") from exc

        if row is None:
            raise IndexNamespaceNotFoundError(index_namespace)
        return int(row[0])

    def _load_bm25_corpus(self, index_namespace: str) -> list[dict[str, Any]]:
        try:
            with self._pool.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(_SQL_BM25_CORPUS, (index_namespace,))
                    rows = cur.fetchall()
        except Exception as exc:
            raise StoreIOError(f"加载 child_chunks BM25 语料失败 ns={index_namespace}: {exc}") from exc

        corpus: list[dict[str, Any]] = []
        for cid, did, pid, cidx, hpath, content, search_text, chash, raw_meta in rows:
            meta = _build_chunk_meta(str(did), str(pid), int(cidx), str(hpath), str(chash), raw_meta)
            corpus.append(
                {
                    "id": str(cid),
                    "text": str(content),
                    "embed_text": str(search_text or content),
                    "meta": meta,
                }
            )
        return corpus

    def _build_snapshot(self, index_namespace: str, revision: int) -> _NamespaceSnapshot:
        self._parent_store.reload()
        parents = self._parent_store.get_all_parents()
        corpus = self._load_bm25_corpus(index_namespace)
        bm25 = BM25Engine(corpus_loader=lambda data=corpus: data, domain_terms=self._bm25_terms, data_dir=self._bm25_data_dir)
        logger.info("PgVectorHybridRetriever built snapshot ns=%s revision=%d parents=%d chunks=%d", index_namespace, revision, len(parents), len(corpus))
        return _NamespaceSnapshot(revision=revision, parents=parents, bm25=bm25, has_corpus=bool(corpus), chunk_count=len(corpus))

    def _swap_snapshot(self, index_namespace: str, snapshot: _NamespaceSnapshot) -> None:
        self._snapshots[index_namespace] = snapshot
        if index_namespace == self._default_namespace:
            self._loaded_revision = snapshot.revision
            self._chunk_count = snapshot.chunk_count

    def _ensure_snapshot(self, index_namespace: str) -> _NamespaceSnapshot:
        current_rev = self._fetch_revision(index_namespace)
        snap = self._snapshots.get(index_namespace)
        if snap is not None and current_rev <= snap.revision:
            return snap

        with self._reload_lock:
            latest_rev = self._fetch_revision(index_namespace)
            snap = self._snapshots.get(index_namespace)
            if snap is not None and latest_rev <= snap.revision:
                return snap
            new_snap = self._build_snapshot(index_namespace, latest_rev)
            self._swap_snapshot(index_namespace, new_snap)
            return new_snap

    def reload(self, index_namespace: str | None = None) -> int:
        """强制双缓冲重建指定命名空间快照并返回最新 revision。"""
        ns = index_namespace or self._default_namespace
        with self._reload_lock:
            latest_rev = self._fetch_revision(ns)
            new_snap = self._build_snapshot(ns, latest_rev)
            self._swap_snapshot(ns, new_snap)
            return new_snap.revision

    def _apply_rerank(
        self,
        question: str,
        candidates: list[dict[str, Any]],
        cfg: RetrievalConfig,
        final_k: int,
    ) -> list[dict[str, Any]]:
        to_rerank = candidates[: max(cfg.rerank_top_n, final_k)]
        doc_texts = [_format_rerank_doc_text(c) for c in to_rerank]
        scores = create_reranker(cfg, self.registry).score(question, doc_texts)
        for item, sc in zip(to_rerank, scores):
            item["rerank_score"] = float(sc)
            item["sim"] = float(sc)
        to_rerank.sort(key=lambda x: x["rerank_score"], reverse=True)
        return to_rerank

    def _collect_and_rank(
        self,
        question: str,
        cfg: RetrievalConfig,
        snapshot: _NamespaceSnapshot,
        ns: str,
        final_k: int,
    ) -> tuple[list[dict[str, Any]], dict[str, int], list[str]]:
        t0 = time.perf_counter()
        dense_hits = (
            self._dense_retriever.dense_search(question, cfg, final_k, index_namespace=ns)
            if cfg.enable_dense
            else []
        )
        t1 = time.perf_counter()
        bm25_hits = (
            snapshot.bm25.search(
                question,
                top_n=max(cfg.bm25_top_n, final_k),
                k1=cfg.bm25_k1,
                b=cfg.bm25_b,
                use_game_dict=cfg.use_game_dict,
            )
            if cfg.enable_bm25 and snapshot.has_corpus
            else []
        )
        t2 = time.perf_counter()
        candidates = fuse_candidates(dense_hits, bm25_hits, cfg)
        warnings: list[str] = []
        t3 = time.perf_counter()
        if cfg.enable_rerank and candidates:
            try:
                candidates = self._apply_rerank(question, candidates, cfg, final_k)
            except RerankAPIError as exc:
                warning = describe_rerank_failure(exc, cfg)
                logger.warning("Rerank degraded to fused ranking: %s", warning)
                warnings.append(warning)
                for item in candidates:
                    # 保留 RRF 融合排序，但将置信分恢复到 [0,1] 语义尺度，避免 1/(k+rank) 被 min_score/拒答阈值误杀
                    item["sim"] = max(float(item.get("dense_sim") or 0.0), float(item.get("sim") or 0.0))
        t4 = time.perf_counter()
        if cfg.min_score > 0:
            candidates = [c for c in candidates if c.get("sim", 0.0) >= cfg.min_score]
        ranked = diversify_candidates(candidates, dedup_parent=cfg.dedup_parent, max_chunks_per_doc=cfg.max_chunks_per_doc)
        stage_ms = {
            "dense": int(round((t1 - t0) * MS_PER_SECOND)),
            "bm25": int(round((t2 - t1) * MS_PER_SECOND)),
            "fuse": int(round((t3 - t2) * MS_PER_SECOND)),
            "rerank": int(round((t4 - t3) * MS_PER_SECOND)),
        }
        return ranked, stage_ms, warnings

    def _run_retrieve(
        self,
        question: str,
        cfg: RetrievalConfig,
        return_k: int | None = None,
        index_namespace: str | None = None,
    ) -> dict[str, Any]:
        if not cfg.enable_dense and not cfg.enable_bm25:
            raise InvalidConfigError("enable_dense 和 enable_bm25 不能同时关闭，至少需开启一路召回。")

        ns = index_namespace or self._default_namespace
        snapshot = self._ensure_snapshot(ns)
        final_k = max(cfg.top_k, return_k or cfg.top_k)
        candidates, stage_ms, warnings = self._collect_and_rank(question, cfg, snapshot, ns, final_k)

        hits = candidates[:final_k]
        primary_hits = hits[: cfg.top_k]
        t_exp = time.perf_counter()
        mode = decide_expand(question, primary_hits) if cfg.expand == DEFAULT_EXPAND_MODE else cfg.expand
        resolved_parents = _resolve_missing_parents(primary_hits, mode, snapshot.parents, self._parent_store)
        evidence = expand_hits_with_budget(primary_hits, mode, resolved_parents, cfg.budget)
        stage_ms["expand"] = int(round((time.perf_counter() - t_exp) * MS_PER_SECOND))
        return {
            "hits": hits, "primary_hits": primary_hits, "mode": mode,
            "evidence": evidence, "parents": resolved_parents,
            "stage_ms": stage_ms, "revision": snapshot.revision,
            "warnings": warnings,
        }

    def retrieve(
        self,
        question: str,
        cfg: RetrievalConfig,
        return_k: int | None = None,
        index_namespace: str | None = None,
    ) -> dict[str, Any]:
        """执行双缓冲感知的 pgvector + BM25 混合检索（与 HybridRetriever 口径一致）。"""
        out = self._run_retrieve(question, cfg, return_k=return_k, index_namespace=index_namespace)
        return {
            k: out[k]
            for k in ("hits", "primary_hits", "mode", "evidence", "parents", "warnings")
        }

    def eval_retrieve(
        self,
        question: str,
        cfg: RetrievalConfig,
        return_k: int | None = None,
        index_namespace: str | None = None,
    ) -> dict[str, Any]:
        """评测专用检索入口（附带各阶段耗时 stage_ms 与命名空间 revision）。"""
        return self._run_retrieve(question, cfg, return_k=return_k, index_namespace=index_namespace)

    def retrieve_structured(
        self,
        question: str,
        cfg: RetrievalConfig | None = None,
        refusal_threshold: float = PRODUCTION_REFUSAL_TOP1_THRESHOLD,
        index_namespace: str | None = None,
    ) -> dict[str, Any]:
        """结构化检索入口（100% 镜像 rag_core.HybridRetriever.retrieve_structured 返回契约）。"""
        active_cfg = cfg or RetrievalConfig.production_default()
        t0 = time.perf_counter()
        out = self.retrieve(question, active_cfg, return_k=active_cfg.top_k, index_namespace=index_namespace)
        retrieval_ms = int(round((time.perf_counter() - t0) * MS_PER_SECOND))
        chunks = expand_hits_structured(out["primary_hits"], out["mode"], out["parents"], active_cfg.budget)
        top1_score = round(float(out["primary_hits"][0]["sim"]), SCORE_DECIMALS) if out["primary_hits"] else 0.0
        return {
            "query": question,
            "expand_mode": out["mode"],
            "top1_score": top1_score,
            "low_confidence": (not chunks) or (top1_score < refusal_threshold),
            "refusal_threshold_hint": refusal_threshold,
            "retrieval_ms": retrieval_ms,
            "chunks": chunks,
            "warnings": out.get("warnings") or [],
        }
