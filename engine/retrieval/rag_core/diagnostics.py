"""向量相似度与全库绝对排名诊断单元（从主检索引擎中独立剥离）。"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np

from engine.retrieval.rag_core.constants import (
    DEFAULT_TOP_K,
    DIAG_REENCODE_VERIFY_LIMIT,
    DIAG_TEXT_PREVIEW_LEN,
    DIAG_TOP_PREVIEW_LEN,
    DIAG_TOP_SHOW_MIN,
    NORM_DECIMALS,
    PCT_DECIMALS,
    PCT_SCALE,
    REENCODE_CONSISTENCY_THRESHOLD,
    SCORE_DECIMALS,
    VECTOR_NORM_EPSILON,
    VECTOR_NORM_TOLERANCE,
)
from engine.retrieval.rag_core.exceptions import IndexNotBuiltError, InvalidConfigError
from engine.retrieval.rag_core.index_store import RuntimeRegistry

logger = logging.getLogger(__name__)


def _count_tokens(tokenizer: Any, text: str) -> int | None:
    if tokenizer is None or not text:
        return None
    try:
        return len(tokenizer.encode(text, add_special_tokens=True))
    except Exception as exc:
        logger.debug("Token counting skipped: %s", exc)
        return None


def _build_embed_text(meta: dict[str, Any], doc_text: str) -> str:
    doc_id = meta.get("doc_id", "")
    hp = meta.get("heading_path", "")
    stem = Path(doc_id).stem if doc_id else ""
    return f"[文档: {stem} | 路径: {hp}]\n{doc_text}"


def _compute_cosine_rankings(embs: np.ndarray, qvec: np.ndarray, q_norm: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    emb_norms = np.linalg.norm(embs, axis=1)
    cos_sims = (embs @ qvec) / np.maximum(emb_norms * q_norm, VECTOR_NORM_EPSILON)
    cos_dists = 1.0 - cos_sims
    order = np.argsort(-cos_sims)
    ranks = np.empty(len(cos_sims), dtype=np.int64)
    ranks[order] = np.arange(1, len(cos_sims) + 1, dtype=np.int64)
    return emb_norms, cos_sims, cos_dists, order, ranks


class VectorRankDiagnostics:
    """直接读取 Chroma 入库向量，执行全库排位与入库健康度体检。"""

    def __init__(self, registry: RuntimeRegistry) -> None:
        self._registry = registry

    def _build_doc_summary(
        self, exp_docs: list[str], target_doc: str, ids: list[str], docs: list[str],
        metas: list[dict[str, Any]], ranks: np.ndarray, cos_sims: np.ndarray,
        topk_sim: float, k_eff: int, max_seq_len: int | None, tokenizer: Any,
    ) -> list[dict[str, Any]]:
        doc_indices: dict[str, list[int]] = {}
        for idx, meta in enumerate(metas):
            did = (meta or {}).get("doc_id", "")
            if did in exp_docs:
                doc_indices.setdefault(did, []).append(idx)

        summary: list[dict[str, Any]] = []
        for did in exp_docs:
            idxs = doc_indices.get(did, [])
            if not idxs:
                summary.append({
                    "doc_id": did, "is_target": did == target_doc, "indexed": False, "chunk_count": 0,
                    "best_rank": None, "best_cosine_sim": None, "gap_to_topk": None, "in_topk": False,
                    "best_chunk_id": "", "best_heading_path": "", "truncated_chunks": 0,
                })
                continue
            best_idx = min(idxs, key=lambda i: int(ranks[i]))
            best_rank, best_sim = int(ranks[best_idx]), float(cos_sims[best_idx])
            trunc_cnt = sum(
                1 for i in idxs
                if max_seq_len and (_count_tokens(tokenizer, _build_embed_text(metas[i] or {}, docs[i] or "")) or 0) > max_seq_len
            )
            summary.append({
                "doc_id": did, "is_target": did == target_doc, "indexed": True, "chunk_count": len(idxs),
                "best_rank": best_rank, "best_cosine_sim": round(best_sim, SCORE_DECIMALS),
                "gap_to_topk": round(topk_sim - best_sim, SCORE_DECIMALS), "in_topk": best_rank <= k_eff,
                "best_chunk_id": ids[best_idx], "best_heading_path": (metas[best_idx] or {}).get("heading_path", ""),
                "truncated_chunks": trunc_cnt,
            })
        return summary

    def _collect_focus_indices(
        self, ids: list[str], metas: list[dict[str, Any]], ranks: np.ndarray,
        target_doc: str, exp_doc_set: set[str], explicit_ids: set[str],
    ) -> list[int]:
        indices: list[int] = []
        for idx, (cid, meta) in enumerate(zip(ids, metas)):
            did = (meta or {}).get("doc_id", "")
            if target_doc and (did == target_doc or cid in explicit_ids):
                indices.append(idx)
            elif not target_doc and explicit_ids and cid in explicit_ids:
                indices.append(idx)
            elif not target_doc and not explicit_ids and did in exp_doc_set:
                indices.append(idx)
        indices.sort(key=lambda i: int(ranks[i]))
        return indices

    def _verify_reencode(
        self, model: Any, qvec: np.ndarray, q_norm: float, embs: np.ndarray,
        emb_norms: np.ndarray, docs: list[str], metas: list[dict[str, Any]], focus_indices: list[int],
    ) -> dict[int, tuple[float, float]]:
        subset = focus_indices[:DIAG_REENCODE_VERIFY_LIMIT]
        if not subset:
            return {}
        inputs = [_build_embed_text(metas[i] or {}, docs[i] or "") for i in subset]
        fresh_vecs = np.asarray(model.encode(inputs, normalize_embeddings=True), dtype=np.float64)
        result: dict[int, tuple[float, float]] = {}
        for idx, fvec in zip(subset, fresh_vecs):
            f_norm = float(np.linalg.norm(fvec))
            re_sim = float(np.dot(fvec, qvec) / max(f_norm * q_norm, VECTOR_NORM_EPSILON))
            cons = float(np.dot(embs[idx], fvec) / max(float(emb_norms[idx]) * f_norm, VECTOR_NORM_EPSILON))
            result[idx] = (re_sim, cons)
        return result

    def _build_target_chunk_row(
        self, idx: int, ids: list[str], docs: list[str], metas: list[dict[str, Any]],
        ranks: np.ndarray, cos_sims: np.ndarray, cos_dists: np.ndarray, emb_norms: np.ndarray,
        top1_sim: float, topk_sim: float, k_eff: int, exp_hp_set: set[str],
        max_seq_len: int | None, tokenizer: Any, reencode_map: dict[int, tuple[float, float]],
    ) -> dict[str, Any]:
        meta = metas[idx] or {}
        hp, txt = meta.get("heading_path", ""), docs[idx] or ""
        sim, dist, rk, snorm = float(cos_sims[idx]), float(cos_dists[idx]), int(ranks[idx]), float(emb_norms[idx])
        norm_ok = abs(snorm - 1.0) <= VECTOR_NORM_TOLERANCE
        tlen = _count_tokens(tokenizer, _build_embed_text(meta, txt))
        truncated = bool(max_seq_len and tlen is not None and tlen > max_seq_len)
        hp_match = bool(exp_hp_set and hp and any(hp == ep or hp.startswith(ep) or ep.startswith(hp) for ep in exp_hp_set))

        anomalies: list[str] = []
        if not norm_ok:
            anomalies.append(f"入库向量范数异常 (L2={snorm:.4f}，期望≈1.0)")
        if truncated:
            anomalies.append(f"文本超长被截断 ({tlen} > {max_seq_len} tokens，尾部内容未编码进向量)")

        re_sim, cons_cos, vec_consistent = None, None, None
        if idx in reencode_map:
            re_sim, cons_cos = reencode_map[idx]
            vec_consistent = cons_cos >= REENCODE_CONSISTENCY_THRESHOLD
            if not vec_consistent:
                anomalies.append(f"入库向量与正文重算不一致 (cos={cons_cos:.4f}，可能索引未同步)")

        preview = txt[:DIAG_TEXT_PREVIEW_LEN] + ("..." if len(txt) > DIAG_TEXT_PREVIEW_LEN else "")
        return {
            "chunk_id": ids[idx], "doc_id": meta.get("doc_id", ""), "heading_path": hp,
            "is_expected_heading": hp_match, "rank": rk, "total_chunks": len(ids),
            "percentile": round(rk / len(ids) * PCT_SCALE, PCT_DECIMALS), "in_topk": rk <= k_eff,
            "cosine_sim": round(sim, SCORE_DECIMALS), "cosine_dist": round(dist, SCORE_DECIMALS),
            "gap_to_top1": round(top1_sim - sim, SCORE_DECIMALS), "gap_to_topk": round(topk_sim - sim, SCORE_DECIMALS),
            "stored_norm": round(snorm, NORM_DECIMALS), "norm_ok": norm_ok, "char_len": len(txt),
            "token_len": tlen, "max_seq_length": max_seq_len, "truncated": truncated,
            "reencode_sim": round(re_sim, SCORE_DECIMALS) if re_sim is not None else None,
            "stored_vs_reencode_cos": round(cons_cos, NORM_DECIMALS) if cons_cos is not None else None,
            "vector_consistent": vec_consistent, "anomalies": anomalies, "text_preview": preview, "text": txt,
        }

    def _build_top_chunks(
        self, order: np.ndarray, ids: list[str], docs: list[str], metas: list[dict[str, Any]],
        cos_sims: np.ndarray, cos_dists: np.ndarray, k_eff: int, target_doc: str, exp_doc_set: set[str],
    ) -> list[dict[str, Any]]:
        top_n = min(max(DIAG_TOP_SHOW_MIN, k_eff), len(ids))
        out: list[dict[str, Any]] = []
        for pos in range(top_n):
            idx = int(order[pos])
            meta = metas[idx] or {}
            did = meta.get("doc_id", "")
            out.append({
                "rank": pos + 1, "chunk_id": ids[idx], "doc_id": did,
                "heading_path": meta.get("heading_path", ""),
                "cosine_sim": round(float(cos_sims[idx]), SCORE_DECIMALS),
                "cosine_dist": round(float(cos_dists[idx]), SCORE_DECIMALS),
                "is_target_doc": did == target_doc, "is_expected_doc": did in exp_doc_set,
                "text_preview": (docs[idx] or "")[:DIAG_TOP_PREVIEW_LEN],
            })
        return out

    def _eval_custom_gt(
        self, model: Any, custom_gt_text: str, qvec: np.ndarray, q_norm: float,
        cos_sims: np.ndarray, topk_sim: float, max_seq_len: int | None, tokenizer: Any,
    ) -> dict[str, Any] | None:
        ctext = (custom_gt_text or "").strip()
        if not ctext:
            return None
        cvec = np.asarray(model.encode(ctext, normalize_embeddings=True), dtype=np.float64)
        c_norm = float(np.linalg.norm(cvec))
        c_sim = float(np.dot(cvec, qvec) / max(c_norm * q_norm, VECTOR_NORM_EPSILON))
        c_tokens = _count_tokens(tokenizer, ctext)
        return {
            "cosine_sim": round(c_sim, SCORE_DECIMALS),
            "cosine_dist": round(1.0 - c_sim, SCORE_DECIMALS),
            "hypothetical_rank": int(np.sum(cos_sims > c_sim)) + 1,
            "total_chunks": len(cos_sims),
            "gap_to_topk": round(topk_sim - c_sim, SCORE_DECIMALS),
            "char_len": len(ctext), "token_len": c_tokens,
            "truncated": bool(max_seq_len and c_tokens is not None and c_tokens > max_seq_len),
        }

    def diagnose(
        self, question: str, embedding_model: str, target_doc: str = "",
        expected_docs: list[str] | None = None, expected_heading_paths: list[str] | None = None,
        chunk_ids: list[str] | None = None, custom_gt_text: str = "",
        top_k: int = DEFAULT_TOP_K, verify_reencode: bool = True,
    ) -> dict[str, Any]:
        query = (question or "").strip()
        if not query:
            raise InvalidConfigError("question 不能为空")

        model = self._registry.get_embed_model(embedding_model)
        col = self._registry.get_collection(embedding_model)
        qvec = np.asarray(model.encode(query, normalize_embeddings=True), dtype=np.float64)
        q_norm = float(np.linalg.norm(qvec))

        raw = col.get(include=["embeddings", "documents", "metadatas"])
        ids, raw_embs, docs, metas = raw.get("ids") or [], raw.get("embeddings"), raw.get("documents") or [], raw.get("metadatas") or []
        if not ids or raw_embs is None or len(raw_embs) == 0:
            raise IndexNotBuiltError(f"模型 {embedding_model} 对应的向量库为空，请先构建索引。")

        embs = np.asarray(raw_embs, dtype=np.float64)
        emb_norms, cos_sims, cos_dists, order, ranks = _compute_cosine_rankings(embs, qvec, q_norm)
        k_eff = max(1, min(int(top_k or DEFAULT_TOP_K), len(ids)))
        top1_sim, topk_sim, median_sim = float(cos_sims[order[0]]), float(cos_sims[order[k_eff - 1]]), float(np.median(cos_sims))
        max_seq_len, tokenizer = getattr(model, "max_seq_length", None), getattr(model, "tokenizer", None)

        exp_docs = list(expected_docs or [])
        if target_doc and target_doc not in exp_docs:
            exp_docs.append(target_doc)
        exp_doc_set, exp_hp_set = set(exp_docs), set(expected_heading_paths or [])
        focus = self._collect_focus_indices(ids, metas, ranks, target_doc, exp_doc_set, set(chunk_ids or []))
        reencode_map = self._verify_reencode(model, qvec, q_norm, embs, emb_norms, docs, metas, focus) if verify_reencode else {}

        return {
            "question": query, "embedding_model": embedding_model,
            "distance_space": (getattr(col, "metadata", None) or {}).get("hnsw:space", "cosine"),
            "dim": int(embs.shape[1]), "max_seq_length": max_seq_len,
            "query_norm": round(q_norm, NORM_DECIMALS), "query_token_len": _count_tokens(tokenizer, query),
            "total_chunks": len(ids), "top_k": k_eff,
            "top1_sim": round(top1_sim, SCORE_DECIMALS), "topk_sim": round(topk_sim, SCORE_DECIMALS),
            "median_sim": round(median_sim, SCORE_DECIMALS), "target_doc": target_doc, "expected_docs": exp_docs,
            "doc_summary": self._build_doc_summary(exp_docs, target_doc, ids, docs, metas, ranks, cos_sims, topk_sim, k_eff, max_seq_len, tokenizer),
            "target_chunks": [
                self._build_target_chunk_row(i, ids, docs, metas, ranks, cos_sims, cos_dists, emb_norms, top1_sim, topk_sim, k_eff, exp_hp_set, max_seq_len, tokenizer, reencode_map)
                for i in focus
            ],
            "top_chunks": self._build_top_chunks(order, ids, docs, metas, cos_sims, cos_dists, k_eff, target_doc, exp_doc_set),
            "custom_gt": self._eval_custom_gt(model, custom_gt_text, qvec, q_norm, cos_sims, topk_sim, max_seq_len, tokenizer),
        }
