"""纯检索离线评测指标计算模块（纯 Python，零跨包导入）。"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from engine.config import DEFAULT_INDEX_NAMESPACE, EvalExperimentType
from apps.workbench.eval_lab.schemas import (
    RetrievalEvalReport,
    RetrievalEvalSearchHit,
    RetrievalEvalSearchResponse,
    RetrievalEvalSummary,
    ScoreSeparationMetrics,
)
from engine.schemas import EvalDatasetItem

_SNIPPET_PREVIEW_CHARS = 220
_ROUND_DIGITS = 4
_LATENCY_ROUND_DIGITS = 2
_P10_QUANTILE = 0.10
_P50_QUANTILE = 0.50
_P90_QUANTILE = 0.90
_P95_QUANTILE = 0.95


def normalize_hp(hp: str) -> str:
    """规范化章节路径字符串（去除首尾空白）。"""
    return (hp or "").strip()


def path_covers(candidate_hp: str, target_hp: str) -> bool:
    """判断 candidate_hp 与 target_hp 是否精确匹配或存在章/节包含关系。"""
    c = normalize_hp(candidate_hp)
    t = normalize_hp(target_hp)
    if not c or not t:
        return False
    return c == t or c.startswith(t + " > ") or t.startswith(c + " > ")


def extract_hit_heading_paths(hit: RetrievalEvalSearchHit) -> list[str]:
    """提取单条命中涵盖的章节路径（兼容 meta.heading_paths_all 与 heading_path）。"""
    paths: list[str] = []
    for raw in (hit.heading_path, str(hit.meta.get("heading_path", ""))):
        hp = normalize_hp(raw)
        if hp and hp not in paths:
            paths.append(hp)
    extra = hit.meta.get("expanded_section_paths") or []
    if isinstance(extra, list):
        for raw in extra:
            hp = normalize_hp(str(raw))
            if hp and hp not in paths:
                paths.append(hp)
    return paths


def hit_matches_heading(hit: RetrievalEvalSearchHit, exp_hp: str) -> bool:
    """判断单条命中是否覆盖了期望章节路径 exp_hp。"""
    return any(path_covers(cand, exp_hp) for cand in extract_hit_heading_paths(hit))


def percentile(values: list[float], q: float) -> float:
    """计算列表的 q 分位数（0.0 <= q <= 1.0）。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = int(round((len(ordered) - 1) * q))
    idx = max(0, min(len(ordered) - 1, idx))
    return ordered[idx]


def mean(values: list[float]) -> float:
    """安全求均值（空列表返回 0.0）。"""
    return sum(values) / len(values) if values else 0.0


def _compute_doc_metrics_at_k(
    top_hits: list[RetrievalEvalSearchHit],
    exp_docs: list[str],
) -> dict[str, float | None]:
    if not exp_docs:
        return {
            "recall": None,
            "precision": None,
            "hit_rate": None,
            "mrr": None,
            "all_docs_hit": None,
        }
    ret_docs = [h.doc_id or str(h.meta.get("doc_id", "")) for h in top_hits]
    ret_doc_set = set(ret_docs)
    matched_docs = [d for d in exp_docs if d in ret_doc_set]
    matched_chunks = sum(1 for d in ret_docs if d in exp_docs)
    first_rank = next((idx for idx, d in enumerate(ret_docs, start=1) if d in exp_docs), None)
    return {
        "recall": len(matched_docs) / len(exp_docs),
        "precision": (matched_chunks / len(top_hits)) if top_hits else 0.0,
        "hit_rate": 1.0 if matched_docs else 0.0,
        "mrr": (1.0 / first_rank) if first_rank else 0.0,
        "all_docs_hit": 1.0 if len(matched_docs) == len(exp_docs) else 0.0,
    }


def _compute_heading_metrics_at_k(
    top_hits: list[RetrievalEvalSearchHit],
    exp_paths: list[str],
) -> tuple[float | None, float | None]:
    if not exp_paths:
        return None, None
    matched = [ep for ep in exp_paths if any(hit_matches_heading(h, ep) for h in top_hits)]
    return (1.0 if matched else 0.0), (len(matched) / len(exp_paths))


def _compute_expand_heading_metrics(
    expanded_paths: list[str],
    exp_paths: list[str],
) -> tuple[float | None, float | None]:
    if not exp_paths:
        return None, None
    matched = [ep for ep in exp_paths if any(path_covers(cp, ep) for cp in expanded_paths)]
    return (1.0 if matched else 0.0), (len(matched) / len(exp_paths))


def _is_item_badcase(
    is_refuse_no_doc: bool,
    primary_metrics: dict[str, float | None],
) -> bool:
    if is_refuse_no_doc:
        return False
    recall = primary_metrics.get("recall")
    heading_hit = primary_metrics.get("heading_hit")
    if recall is not None and recall < 1.0:
        return True
    return heading_hit is not None and heading_hit < 1.0


def _format_hit_breakdown(
    hits: list[RetrievalEvalSearchHit],
    primary_k: int,
    exp_docs: list[str],
    exp_paths: list[str],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for idx, hit in enumerate(hits[:primary_k], start=1):
        doc_id = hit.doc_id or str(hit.meta.get("doc_id", ""))
        rerank_raw = hit.meta.get("rerank_score")
        rows.append(
            {
                "rank": idx,
                "sim": round(hit.score, _ROUND_DIGITS),
                "dense_sim": round(float(hit.meta.get("dense_sim", 0.0)), _ROUND_DIGITS),
                "bm25_score": round(float(hit.meta.get("bm25_score", 0.0)), _ROUND_DIGITS),
                "rerank_score": round(float(rerank_raw), _ROUND_DIGITS) if rerank_raw is not None else None,
                "doc_id": doc_id,
                "heading_path": hit.heading_path or str(hit.meta.get("heading_path", "")),
                "hit_doc": doc_id in exp_docs,
                "hit_heading": any(hit_matches_heading(hit, ep) for ep in exp_paths),
                "snippet": hit.text[:_SNIPPET_PREVIEW_CHARS],
            }
        )
    return rows


def evaluate_single_item(
    item: EvalDatasetItem,
    search_resp: RetrievalEvalSearchResponse,
    k_list: list[int],
    primary_k: int,
    latency_ms: float,
) -> dict[str, Any]:
    """计算单条评测样本在多个 K 值上的纯检索指标。"""
    exp_docs = list(dict.fromkeys(item.expected_docs))
    exp_paths = list(dict.fromkeys(item.expected_heading_paths))
    is_refuse_no_doc = len(exp_docs) == 0
    hits = search_resp.hits
    top1_sim = hits[0].score if hits else 0.0

    per_k: dict[str, dict[str, float | None]] = {}
    for k in k_list:
        top_hits = hits[:k]
        doc_m = _compute_doc_metrics_at_k(top_hits, exp_docs)
        h_hit, h_recall = _compute_heading_metrics_at_k(top_hits, exp_paths)
        per_k[str(k)] = {**doc_m, "heading_hit": h_hit, "heading_recall": h_recall}

    exp_hit, exp_recall = _compute_expand_heading_metrics(search_resp.expanded_heading_paths, exp_paths)
    pk_metrics = per_k[str(primary_k)]
    return {
        "id": item.id,
        "question": item.question,
        "category": item.category,
        "role": item.role,
        "difficulty": item.difficulty,
        "expected_behavior": item.expected_behavior.value,
        "is_unanswerable": item.is_unanswerable,
        "has_expected_docs": not is_refuse_no_doc,
        "expected_docs": exp_docs,
        "expected_heading_paths": exp_paths,
        "top1_sim": round(top1_sim, _ROUND_DIGITS),
        "expand_mode": search_resp.expand_mode,
        "evidence_count": len(search_resp.evidence),
        "evidence_chars": sum(ev.char_len for ev in search_resp.evidence),
        "per_k": per_k,
        "expand_heading_hit": exp_hit,
        "expand_heading_recall": exp_recall,
        "is_badcase": _is_item_badcase(is_refuse_no_doc, pk_metrics),
        "latency_ms": round(latency_ms, _LATENCY_ROUND_DIGITS),
        "hits": _format_hit_breakdown(hits, primary_k, exp_docs, exp_paths),
    }


def aggregate_subset(results: list[dict[str, Any]], k_str: str) -> dict[str, Any]:
    """汇总全集或子集在指定 K 值下的平均指标。"""
    doc_items = [r for r in results if r["per_k"][k_str]["recall"] is not None]
    heading_items = [r for r in results if r["per_k"][k_str]["heading_hit"] is not None]
    multi_doc_items = [r for r in doc_items if len(r["expected_docs"]) >= 2]
    exp_heading_items = [r for r in results if r["expand_heading_recall"] is not None]

    return {
        "count": len(results),
        "doc_eval_count": len(doc_items),
        "heading_eval_count": len(heading_items),
        "multi_doc_count": len(multi_doc_items),
        "recall": round(mean([r["per_k"][k_str]["recall"] for r in doc_items]), _ROUND_DIGITS),
        "precision": round(mean([r["per_k"][k_str]["precision"] for r in doc_items]), _ROUND_DIGITS),
        "hit_rate": round(mean([r["per_k"][k_str]["hit_rate"] for r in doc_items]), _ROUND_DIGITS),
        "mrr": round(mean([r["per_k"][k_str]["mrr"] for r in doc_items]), _ROUND_DIGITS),
        "heading_hit": round(mean([r["per_k"][k_str]["heading_hit"] for r in heading_items]), _ROUND_DIGITS),
        "heading_recall": round(mean([r["per_k"][k_str]["heading_recall"] for r in heading_items]), _ROUND_DIGITS),
        "multi_doc_all_hit": (
            round(mean([r["per_k"][k_str]["all_docs_hit"] for r in multi_doc_items]), _ROUND_DIGITS)
            if multi_doc_items
            else None
        ),
        "expand_heading_hit": (
            round(mean([r["expand_heading_hit"] for r in exp_heading_items]), _ROUND_DIGITS)
            if exp_heading_items
            else None
        ),
        "expand_heading_recall": (
            round(mean([r["expand_heading_recall"] for r in exp_heading_items]), _ROUND_DIGITS)
            if exp_heading_items
            else None
        ),
    }


def compute_score_separation(results: list[dict[str, Any]]) -> ScoreSeparationMetrics:
    """计算可答题与库外拒答题的 Top-1 相似度分离度。"""
    ans_sims = [
        float(r["top1_sim"])
        for r in results
        if r["has_expected_docs"] and not r["is_unanswerable"]
    ]
    refuse_sims = [float(r["top1_sim"]) for r in results if not r["has_expected_docs"]]
    gap = (
        round(mean(ans_sims) - mean(refuse_sims), _ROUND_DIGITS)
        if (ans_sims and refuse_sims)
        else None
    )
    return ScoreSeparationMetrics(
        answerable_count=len(ans_sims),
        answerable_top1_mean=round(mean(ans_sims), _ROUND_DIGITS),
        answerable_top1_p10=round(percentile(ans_sims, _P10_QUANTILE), _ROUND_DIGITS),
        refuse_count=len(refuse_sims),
        refuse_top1_mean=round(mean(refuse_sims), _ROUND_DIGITS),
        refuse_top1_p90=round(percentile(refuse_sims, _P90_QUANTILE), _ROUND_DIGITS),
        gap_mean=gap,
    )


def build_retrieval_report(
    run_id: str,
    eval_type: EvalExperimentType,
    tag: str,
    experiment_group: str,
    index_namespace: str,
    embedding_model: str,
    revision: int,
    retrieval_params: dict[str, Any],
    results: list[dict[str, Any]],
    k_list: list[int],
    primary_k: int,
    skipped_llm_only: int,
    latencies_ms: list[float],
) -> RetrievalEvalReport:
    """汇总单次纯检索评测结果并构建完整报告。"""
    by_k = {str(k): aggregate_subset(results, str(k)) for k in k_list}
    primary_summary = by_k[str(primary_k)]
    categories = sorted({r["category"] for r in results if r["category"]})
    by_category = {
        cat: aggregate_subset([r for r in results if r["category"] == cat], str(primary_k))
        for cat in categories
    }
    roles = sorted({r["role"] for r in results if r["role"]})
    by_role = {
        role: aggregate_subset([r for r in results if r["role"] == role], str(primary_k))
        for role in roles
    }
    badcases = [r for r in results if r["is_badcase"]]
    expand_dist = dict(Counter(r["expand_mode"] for r in results))
    summary = RetrievalEvalSummary(
        **primary_summary,
        skipped_llm_only=skipped_llm_only,
        badcase_count=len(badcases),
        avg_latency_ms=round(mean(latencies_ms), _LATENCY_ROUND_DIGITS),
        p50_latency_ms=round(percentile(latencies_ms, _P50_QUANTILE), _LATENCY_ROUND_DIGITS),
        p95_latency_ms=round(percentile(latencies_ms, _P95_QUANTILE), _LATENCY_ROUND_DIGITS),
        expand_distribution=expand_dist,
    )
    return RetrievalEvalReport(
        run_id=run_id,
        eval_type=eval_type,
        tag=tag,
        experiment_group=experiment_group,
        index_namespace=index_namespace or DEFAULT_INDEX_NAMESPACE,
        embedding_model=embedding_model,
        revision=revision,
        retrieval_params=retrieval_params,
        summary=summary,
        by_k=by_k,
        by_category=by_category,
        by_role=by_role,
        score_separation=compute_score_separation(results),
        badcases=badcases,
        items=results,
        created_at=datetime.now(timezone.utc),
    )
