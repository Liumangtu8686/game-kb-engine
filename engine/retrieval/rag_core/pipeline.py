"""可控混合检索管道：Dense -> BM25 -> RRF/线性融合 -> Rerank -> 滤噪/限流 -> 父块展开。"""
from __future__ import annotations

import time
import logging
from typing import Any

from engine.retrieval.rag_core.config import RetrievalConfig
from engine.retrieval.rag_core.constants import (
    API_RERANK_MODE,
    DEFAULT_EXPAND_MODE,
    DEFAULT_RERANK_MODE,
    LATENCY_DECIMALS,
    MS_PER_SECOND,
    PRODUCTION_REFUSAL_TOP1_THRESHOLD,
    SCORE_DECIMALS,
)
from engine.retrieval.rag_core.diagnostics import VectorRankDiagnostics
from engine.retrieval.rag_core.exceptions import InvalidConfigError, RerankAPIError
from engine.retrieval.rag_core.expander import decide_expand, expand_hits_structured, expand_hits_with_budget
from engine.retrieval.rag_core.index_store import RuntimeRegistry
from engine.retrieval.rag_core.ranking import diversify_candidates, fuse_candidates
from engine.retrieval.rag_core.reranker import create_reranker, describe_rerank_failure, resolve_rerank_api_settings

logger = logging.getLogger(__name__)

_SAMPLE_TEST_QUERY = "每日体力刷新时间是几点？"
_SAMPLE_TEST_DOCS = [
    "每日体力在凌晨 5:00 自动重置并恢复至上限。",
    "战舰升星需要消耗同名战舰碎片与通用蓝图。",
]


class HybridRetriever:
    """生产级混合检索引擎（通过依赖注入组合注册表与诊断单元）。"""

    def __init__(
        self,
        registry: RuntimeRegistry | None = None,
        diagnostics: VectorRankDiagnostics | None = None,
    ) -> None:
        self.registry = registry or RuntimeRegistry()
        self._diagnostics = diagnostics or VectorRankDiagnostics(self.registry)

    def _dense_search(self, question: str, cfg: RetrievalConfig, final_k: int) -> list[dict[str, Any]]:
        model = self.registry.get_embed_model(cfg.embedding_model)
        col = self.registry.get_collection(cfg.embedding_model)
        fetch_n = max(cfg.dense_top_n, final_k)
        qvec = model.encode(question, normalize_embeddings=True)
        res = col.query(query_embeddings=[qvec.tolist()], n_results=fetch_n)
        return [
            {
                "id": res["ids"][0][i],
                "dense_sim": float(1.0 - res["distances"][0][i]),
                "meta": res["metadatas"][0][i],
                "text": res["documents"][0][i],
            }
            for i in range(len(res["ids"][0]))
        ]

    def _bm25_search(self, question: str, cfg: RetrievalConfig, final_k: int) -> list[dict[str, Any]]:
        return self.registry.bm25.search(
            question,
            top_n=max(cfg.bm25_top_n, final_k),
            k1=cfg.bm25_k1,
            b=cfg.bm25_b,
            use_game_dict=cfg.use_game_dict,
        )

    def _apply_rerank(
        self,
        question: str,
        candidates: list[dict[str, Any]],
        cfg: RetrievalConfig,
        final_k: int,
    ) -> list[dict[str, Any]]:
        to_rerank = candidates[: max(cfg.rerank_top_n, final_k)]
        doc_texts = [f"[{c['meta'].get('heading_path', '')}]\n{c['text']}" for c in to_rerank]
        scores = create_reranker(cfg, self.registry).score(question, doc_texts)
        for item, sc in zip(to_rerank, scores):
            item["rerank_score"] = float(sc)
            item["sim"] = float(sc)
        to_rerank.sort(key=lambda x: x["rerank_score"], reverse=True)
        return to_rerank

    def retrieve(
        self,
        question: str,
        cfg: RetrievalConfig,
        return_k: int | None = None,
    ) -> dict[str, Any]:
        """执行完整纯检索（100% 保持与既有纯检索评测口径一致）。"""
        if not cfg.enable_dense and not cfg.enable_bm25:
            raise InvalidConfigError("enable_dense 和 enable_bm25 不能同时关闭，至少需开启一路召回。")

        final_k = max(cfg.top_k, return_k or cfg.top_k)
        dense_hits = self._dense_search(question, cfg, final_k) if cfg.enable_dense else []
        bm25_hits = self._bm25_search(question, cfg, final_k) if cfg.enable_bm25 else []

        candidates = fuse_candidates(dense_hits, bm25_hits, cfg)
        warnings: list[str] = []
        if cfg.enable_rerank and candidates:
            try:
                candidates = self._apply_rerank(question, candidates, cfg, final_k)
            except RerankAPIError as exc:
                warning = describe_rerank_failure(exc, cfg)
                logger.warning("Rerank degraded to fused ranking: %s", warning)
                warnings.append(warning)
        if cfg.min_score > 0:
            candidates = [c for c in candidates if c.get("sim", 0.0) >= cfg.min_score]
        candidates = diversify_candidates(
            candidates,
            dedup_parent=cfg.dedup_parent,
            max_chunks_per_doc=cfg.max_chunks_per_doc,
        )

        hits = candidates[:final_k]
        primary_hits = hits[: cfg.top_k]
        parents = self.registry.get_parents()
        mode = decide_expand(question, primary_hits) if cfg.expand == DEFAULT_EXPAND_MODE else cfg.expand
        evidence = expand_hits_with_budget(primary_hits, mode, parents, cfg.budget)
        return {
            "hits": hits,
            "primary_hits": primary_hits,
            "mode": mode,
            "evidence": evidence,
            "parents": parents,
            "warnings": warnings,
        }

    def retrieve_structured(
        self,
        question: str,
        cfg: RetrievalConfig | None = None,
        refusal_threshold: float = PRODUCTION_REFUSAL_TOP1_THRESHOLD,
    ) -> dict[str, Any]:
        """生产级结构化检索入口（供 retrieval_mcp 直接透出，免去二次拼装）。"""
        active_cfg = cfg or RetrievalConfig.production_default()
        t0 = time.perf_counter()
        out = self.retrieve(question, active_cfg, return_k=active_cfg.top_k)
        retrieval_ms = int(round((time.perf_counter() - t0) * MS_PER_SECOND))

        chunks = expand_hits_structured(
            out["primary_hits"], out["mode"], out["parents"], active_cfg.budget
        )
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

    def test_rerank_connection(self, cfg: RetrievalConfig) -> dict[str, Any]:
        t0 = time.perf_counter()
        mode = (cfg.rerank_mode or DEFAULT_RERANK_MODE).strip().lower()
        scores = create_reranker(cfg, self.registry).score(_SAMPLE_TEST_QUERY, _SAMPLE_TEST_DOCS)
        if mode == API_RERANK_MODE:
            url, _, model, _ = resolve_rerank_api_settings(cfg)
            target_desc = f"{cfg.rerank_api_provider} | {model} ({url})"
        else:
            target_desc = f"{DEFAULT_RERANK_MODE} | {cfg.rerank_model}"
        return {
            "mode": mode,
            "target": target_desc,
            "latency_ms": round((time.perf_counter() - t0) * MS_PER_SECOND, LATENCY_DECIMALS),
            "relevant_score": round(scores[0], SCORE_DECIMALS),
            "irrelevant_score": round(scores[1], SCORE_DECIMALS),
            "order_correct": scores[0] > scores[1],
        }

    def diagnose_vector_rank(self, **kwargs: Any) -> dict[str, Any]:
        return self._diagnostics.diagnose(**kwargs)
