"""父块自适应展开策略（同时提供旧二元组与 MCP 结构化证据两种输出）。"""
from __future__ import annotations

from typing import Any

from engine.retrieval.rag_core.constants import (
    DOC_EXPAND_BUDGET_MULTIPLIER,
    DOC_EXPAND_MIN_BUDGET,
    DOC_EXPAND_WORDS,
    GLOBAL_EXPAND_WORDS,
    SAME_PARENT_EXPAND_THRESHOLD,
    SCORE_DECIMALS,
)

_MODE_TO_META_KEY = {
    "section": "parent_id",
    "chapter": "chapter_id",
    "doc": "doc_parent_id",
}


def decide_expand(question: str, hits: list[dict[str, Any]]) -> str:
    """根据问题意图与命中父块集中度决定展开层级。"""
    if any(word in question for word in DOC_EXPAND_WORDS):
        return "doc"
    if any(word in question for word in GLOBAL_EXPAND_WORDS):
        return "chapter"
    parent_ids = [h["meta"]["parent_id"] for h in hits if h.get("meta")]
    if parent_ids and max(parent_ids.count(pid) for pid in set(parent_ids)) >= SAME_PARENT_EXPAND_THRESHOLD:
        return "section"
    return "none"


def expand_hits_with_budget(
    hits: list[dict[str, Any]],
    mode: str,
    parents: dict[str, dict[str, Any]],
    budget: int,
) -> list[tuple[str, str]]:
    """按字数预算展开父块，返回 [(heading_path, text)]（兼容纯检索评测）。"""
    chunks = expand_hits_structured(hits, mode, parents, budget)
    return [(c["heading_path"], c["expanded_text"]) for c in chunks]


def expand_hits_structured(
    hits: list[dict[str, Any]],
    mode: str,
    parents: dict[str, dict[str, Any]],
    budget: int,
) -> list[dict[str, Any]]:
    """按字数预算展开父块，保留完整元数据与多路分（直供 retrieval_mcp 与 LLM 溯源）。"""
    if mode == "none":
        return [_build_chunk_item(idx, hit, parents, None) for idx, hit in enumerate(hits, start=1)]

    meta_key = _MODE_TO_META_KEY[mode]
    limit = max(budget * DOC_EXPAND_BUDGET_MULTIPLIER, DOC_EXPAND_MIN_BUDGET) if mode == "doc" else budget
    seen: set[str] = set()
    total_chars = 0
    results: list[dict[str, Any]] = []

    for hit in hits:
        meta = hit.get("meta") or {}
        pid = meta.get(meta_key) or meta.get("parent_id") or hit.get("id", "")
        if pid in seen:
            continue
        seen.add(pid)
        parent = parents.get(pid)
        use_parent = parent is not None and (total_chars + parent["char_len"] <= limit)
        item = _build_chunk_item(len(results) + 1, hit, parents, parent if use_parent else None)
        total_chars += len(item["expanded_text"])
        results.append(item)
    return results


def _build_chunk_item(
    index: int,
    hit: dict[str, Any],
    parents: dict[str, dict[str, Any]],
    parent: dict[str, Any] | None,
) -> dict[str, Any]:
    meta = hit.get("meta") or {}
    doc_id = meta.get("doc_id", "")
    doc_parent = parents.get(f"{doc_id}#DOC") or {}
    doc_hash = meta.get("doc_hash") or doc_parent.get("content_hash", "")
    heading_path = parent["heading_path"] if parent else meta.get("heading_path", "")
    expanded_text = parent["text"] if parent else hit.get("text", "")
    rerank_val = hit.get("rerank_score")
    return {
        "index": index,
        "doc_id": doc_id,
        "doc_hash": doc_hash,
        "parent_id": parent["parent_id"] if parent else meta.get("parent_id", ""),
        "heading_path": heading_path,
        "score": round(float(hit.get("sim", 0.0)), SCORE_DECIMALS),
        "expanded_text": expanded_text,
        "debug_scores": {
            "dense": round(float(hit.get("dense_sim", 0.0)), SCORE_DECIMALS),
            "bm25": round(float(hit.get("bm25_score", 0.0)), SCORE_DECIMALS),
            "rrf": round(float(hit.get("fusion_score", 0.0)), SCORE_DECIMALS),
            "rerank": round(float(rerank_val), SCORE_DECIMALS) if rerank_val is not None else None,
        },
    }
