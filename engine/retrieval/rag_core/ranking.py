"""多路召回融合（RRF / 线性加权）与多样性限流（同父块去重 + 两阶段补位）。"""
from __future__ import annotations

from typing import Any

from engine.retrieval.rag_core.config import RetrievalConfig


def _merge_hit_lists(
    dense_hits: list[dict[str, Any]],
    bm25_hits: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    for rank, hit in enumerate(dense_hits, start=1):
        cid = hit["id"]
        merged[cid] = {
            "id": cid,
            "meta": hit["meta"],
            "text": hit["text"],
            "dense_sim": hit["dense_sim"],
            "dense_rank": rank,
            "bm25_score": 0.0,
            "bm25_rank": None,
        }
    for rank, hit in enumerate(bm25_hits, start=1):
        cid = hit["id"]
        if cid not in merged:
            merged[cid] = {
                "id": cid,
                "meta": hit["meta"],
                "text": hit["text"],
                "dense_sim": 0.0,
                "dense_rank": None,
                "bm25_score": hit["bm25_score"],
                "bm25_rank": rank,
            }
            continue
        merged[cid]["bm25_score"] = hit["bm25_score"]
        merged[cid]["bm25_rank"] = rank
    return list(merged.values())


def _apply_rrf_scores(items: list[dict[str, Any]], cfg: RetrievalConfig) -> None:
    for item in items:
        score = 0.0
        if item["dense_rank"] is not None:
            score += cfg.dense_weight / (cfg.rrf_k + item["dense_rank"])
        if item["bm25_rank"] is not None:
            score += cfg.bm25_weight / (cfg.rrf_k + item["bm25_rank"])
        item["fusion_score"] = score
        item["sim"] = score


def _apply_linear_scores(items: list[dict[str, Any]], cfg: RetrievalConfig) -> None:
    max_bm25 = max((it["bm25_score"] for it in items), default=1.0) or 1.0
    weight_sum = (cfg.dense_weight + cfg.bm25_weight) or 1.0
    for item in items:
        norm_bm25 = item["bm25_score"] / max_bm25
        score = (cfg.dense_weight * item["dense_sim"] + cfg.bm25_weight * norm_bm25) / weight_sum
        item["fusion_score"] = score
        item["sim"] = score


def fuse_candidates(
    dense_hits: list[dict[str, Any]],
    bm25_hits: list[dict[str, Any]],
    cfg: RetrievalConfig,
) -> list[dict[str, Any]]:
    """融合 Dense 与 BM25 候选集并按融合分降序排序。"""
    items = _merge_hit_lists(dense_hits, bm25_hits)
    if not items:
        return []

    both_on = cfg.enable_dense and cfg.enable_bm25
    if both_on and cfg.enable_rrf:
        _apply_rrf_scores(items, cfg)
    elif both_on:
        _apply_linear_scores(items, cfg)
    elif cfg.enable_dense:
        for item in items:
            item["fusion_score"] = item["dense_sim"]
            item["sim"] = item["dense_sim"]
    else:
        for item in items:
            item["fusion_score"] = item["bm25_score"]
            item["sim"] = item["bm25_score"]

    items.sort(key=lambda x: x["sim"], reverse=True)
    return items


def _dedup_by_parent(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen_parents: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for cand in candidates:
        pid = (cand.get("meta") or {}).get("parent_id") or cand.get("id")
        if pid in seen_parents:
            continue
        seen_parents.add(pid)
        deduped.append(cand)
    return deduped


def diversify_candidates(
    candidates: list[dict[str, Any]],
    dedup_parent: bool = False,
    max_chunks_per_doc: int = 0,
) -> list[dict[str, Any]]:
    """同父块去重 + 同文档限流（两阶段补位，防止主文档霸榜挤掉跨文档证据）。"""
    cap = int(max_chunks_per_doc or 0)
    if not candidates or (not dedup_parent and cap <= 0):
        return candidates

    pool = _dedup_by_parent(candidates) if dedup_parent else candidates
    if cap <= 0:
        return pool

    doc_counts: dict[str, int] = {}
    selected: list[dict[str, Any]] = []
    overflow: list[dict[str, Any]] = []
    for cand in pool:
        doc_id = (cand.get("meta") or {}).get("doc_id") or cand.get("id")
        count = doc_counts.get(doc_id, 0)
        if count < cap:
            doc_counts[doc_id] = count + 1
            selected.append(cand)
        else:
            overflow.append(cand)
    return selected + overflow
