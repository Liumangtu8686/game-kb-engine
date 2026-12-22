"""问答编排器的轨迹解析、证据吸收与摘要辅助函数。"""
from __future__ import annotations

import json
import time
from typing import Any

from engine.config import (
    DB_TOOL_NAMES,
    DEEP_STOP_REASON_CLARIFY,
    DEFAULT_DB_EVIDENCE_MAX_ROWS_PREVIEW,
    FAST_PATH_GOLDEN_QA_DIRECT,
    GOLDEN_QA_STATUS_ACTIVE,
    MCP_DOMAIN_DB,
    MS_PER_SECOND,
    STANDARD_RETRIEVAL_REFUSAL_TEXT,
    TOOL_READ_DOC_SECTION,
    TOOL_SEARCH_GAME_DOCS,
    TOOL_SEARCH_GOLDEN_QA,
    RefusalStage,
)
from engine.orchestration.prompts import format_chunks_block
from engine.schemas import (
    BoundDocRef,
    ChatResponse,
    ChatTrace,
    DBEvidenceItem,
    DebugScoresRef,
    DeepTraceSummary,
    GoldenQAHitRef,
    LLMUsage,
    QueryPlan,
    RetrievedChunkRef,
)

_TOOL_SUMMARY_MAX_LEN = 180
_DB_PREVIEW_MAX_CHARS = 2000


def elapsed_ms(start_perf: float) -> int:
    """计算经过毫秒数。"""
    return max(0, int((time.perf_counter() - start_perf) * MS_PER_SECOND))


def merge_usage(left: LLMUsage, right: LLMUsage | None) -> LLMUsage:
    """累加多次 LLM 调用的 Token 统计。"""
    if right is None:
        return left
    return LLMUsage(
        prompt_tokens=left.prompt_tokens + right.prompt_tokens,
        completion_tokens=left.completion_tokens + right.completion_tokens,
        total_tokens=left.total_tokens + right.total_tokens,
    )


def parse_chunks(raw_chunks: list[dict[str, Any]], start_index: int = 1) -> list[RetrievedChunkRef]:
    """将 MCP 返回的片段列表转换为 RetrievedChunkRef。"""
    items: list[RetrievedChunkRef] = []
    for offset, raw in enumerate(raw_chunks):
        debug = raw.get("debug_scores") or {}
        items.append(
            RetrievedChunkRef(
                index=int(raw.get("index") or (start_index + offset)),
                doc_id=str(raw.get("doc_id") or ""),
                doc_hash=str(raw.get("doc_hash") or ""),
                parent_id=str(raw.get("parent_id") or ""),
                heading_path=str(raw.get("heading_path") or ""),
                score=float(raw.get("score") or 0.0),
                expanded_text=str(raw.get("expanded_text") or ""),
                debug_scores=DebugScoresRef(
                    dense=float(debug.get("dense") or 0.0),
                    bm25=float(debug.get("bm25") or 0.0),
                    rrf=float(debug.get("rrf") or 0.0),
                    rerank=debug.get("rerank"),
                ),
            )
        )
    return items


def is_chunk_above_rerank_threshold(chunk: RetrievedChunkRef, min_score: float) -> bool:
    """判断单个片段是否通过精排最低相关性硬阈值（未启用精排仅 RRF 回退时不误杀）。"""
    if min_score <= 0.0:
        return True
    if chunk.debug_scores.rerank is not None:
        return chunk.debug_scores.rerank >= min_score
    if chunk.debug_scores.rrf > 0.0:
        return True
    return chunk.score >= min_score


def filter_chunks_by_rerank_score(
    chunks: list[RetrievedChunkRef],
    min_score: float,
) -> tuple[list[RetrievedChunkRef], int]:
    """按精排硬阈值丢弃低分片段并重新连续编号 [1]..[N]，返回 (保留片段, 过滤数)。"""
    kept: list[RetrievedChunkRef] = []
    dropped = 0
    for chunk in chunks:
        if is_chunk_above_rerank_threshold(chunk, min_score):
            kept.append(chunk.model_copy(update={"index": len(kept) + 1}))
        else:
            dropped += 1
    return kept, dropped


def merge_multi_query_chunks(
    docs_list: list[dict[str, Any]],
    min_score: float,
    max_chunks: int,
) -> tuple[list[RetrievedChunkRef], int, str, list[str]]:
    """去重合并多条改写子查询结果，执行精排硬阈值过滤与重编号。"""
    best_by_key: dict[str, RetrievedChunkRef] = {}
    expand_mode = "none"
    warnings: list[str] = []
    for docs_res in docs_list:
        if docs_res.get("expand_mode"):
            expand_mode = str(docs_res.get("expand_mode"))
        for item in docs_res.get("warnings") or []:
            text = str(item).strip()
            if text and text not in warnings:
                warnings.append(text)
        for chunk in parse_chunks(docs_res.get("chunks") or []):
            key = chunk.parent_id or f"{chunk.doc_id}:{chunk.heading_path}"
            prev = best_by_key.get(key)
            if prev is None or chunk.score > prev.score:
                best_by_key[key] = chunk
    merged = sorted(best_by_key.values(), key=lambda c: c.score, reverse=True)
    kept, dropped = filter_chunks_by_rerank_score(merged, min_score)
    final_chunks = [c.model_copy(update={"index": i}) for i, c in enumerate(kept[:max_chunks], start=1)]
    return final_chunks, dropped, expand_mode, warnings


def is_active_golden_hit(hit: GoldenQAHitRef) -> bool:
    """判断黄金错题命中条目是否为 active 且非 stale 状态。"""
    return (not hit.is_stale) and hit.status.lower() == GOLDEN_QA_STATUS_ACTIVE


def should_hard_refuse(
    chunks: list[RetrievedChunkRef],
    top1_score: float,
    golden_hits: list[GoldenQAHitRef],
    refusal_threshold: float,
    db_evidence: list[DBEvidenceItem] | None = None,
) -> bool:
    """检索层硬拒答判定（0 LLM 成本；命中 Golden QA 或 DB 证据时不触发硬拒答）。"""
    if golden_hits or db_evidence:
        return False
    if not chunks:
        return True
    return top1_score < refusal_threshold


def select_direct_golden_hit(
    golden_hits: list[GoldenQAHitRef],
    direct_enabled: bool,
    direct_threshold: float,
) -> tuple[int, GoldenQAHitRef] | None:
    """若启用高置信度直出且存在达标的 active 非 stale 错题，返回 (1-based 序号, 命中条目)。"""
    if not direct_enabled:
        return None
    active_hits = [
        (idx, hit) for idx, hit in enumerate(golden_hits, start=1) if is_active_golden_hit(hit)
    ]
    if not active_hits:
        return None
    best_idx, best_hit = max(active_hits, key=lambda pair: pair[1].similarity)
    return (best_idx, best_hit) if best_hit.similarity >= direct_threshold else None


def parse_golden_hits(raw_hits: list[dict[str, Any]]) -> list[GoldenQAHitRef]:
    """将 MCP 返回的黄金错题命中列表转换为 GoldenQAHitRef，并过滤 stale/非 active 条目。"""
    hits: list[GoldenQAHitRef] = []
    for raw in raw_hits:
        bound = [
            BoundDocRef(doc_id=str(b.get("doc_id") or ""), doc_hash=str(b.get("doc_hash") or ""))
            for b in (raw.get("bound_docs") or [])
        ]
        hit = GoldenQAHitRef(
            qa_id=str(raw.get("qa_id") or ""),
            question=str(raw.get("question") or ""),
            verified_answer=str(raw.get("verified_answer") or ""),
            reasoning_note=str(raw.get("reasoning_note") or ""),
            bound_docs=bound,
            similarity=float(raw.get("similarity") or 0.0),
            status=str(raw.get("status") or GOLDEN_QA_STATUS_ACTIVE),
            is_stale=bool(raw.get("is_stale", False)),
            project_id=str(raw.get("project_id") or ""),
            environment=str(raw.get("environment") or ""),
            data_version=str(raw.get("data_version") or ""),
        )
        if is_active_golden_hit(hit):
            hits.append(hit)
    return hits


def summarize_tool_payload(payload: dict[str, Any]) -> str:
    """生成前端折叠面板展示用的工具返回摘要。"""
    if "chunks" in payload:
        return f"命中片段 {len(payload.get('chunks') or [])} 条, top1={payload.get('top1_score', 0.0)}"
    if "tables" in payload:
        return f"数据库表清单 {len(payload.get('tables') or [])} 张"
    if "rows" in payload:
        return f"数据库查询返回 {payload.get('row_count', len(payload.get('rows') or []))} 行"
    if "columns" in payload and "table_name" in payload:
        return f"表 {payload.get('table_name')} 共 {len(payload.get('columns') or [])} 列"
    if "hits" in payload:
        hits = payload.get("hits") or []
        if hits and isinstance(hits[0], dict) and "match_type" in hits[0]:
            return f"Schema 检索命中 {len(hits)} 条"
        return f"命中黄金错题 {len(hits)} 条"
    if "docs" in payload:
        return f"文档列表 {len(payload.get('docs') or [])} 篇"
    if "nodes" in payload:
        return f"目录节点 {len(payload.get('nodes') or [])} 个"
    if "text" in payload:
        return f"读取原文 {len(str(payload.get('text') or ''))} 字符"
    return json.dumps(payload, ensure_ascii=False)[:_TOOL_SUMMARY_MAX_LEN]


def build_trace_init_payload(trace: ChatTrace) -> dict[str, Any]:
    """构造 trace_init SSE 事件载荷。"""
    return {
        "request_id": trace.request_id,
        "mode": trace.mode.value,
        "intent": trace.intent.value,
        "intent_reason": trace.intent_reason,
        "original_query": trace.original_query,
        "is_topic_shift": trace.is_topic_shift,
        "standalone_query": trace.standalone_query,
        "rewritten_query": trace.rewritten_query,
        "expand_mode": trace.expand_mode,
        "fast_path": trace.fast_path,
        "top1_score": trace.top1_score,
        "retrieval_ms": trace.retrieval_ms,
        "refusal_stage": trace.refusal_stage.value,
        "chunks": [c.model_dump(mode="json") for c in trace.chunks],
        "filtered_low_score_chunks": trace.filtered_low_score_chunks,
        "cited_images": [img.model_dump(mode="json") for img in trace.cited_images],
        "db_evidence": [d.model_dump(mode="json") for d in trace.db_evidence],
        "recalled_sql_examples": [s.model_dump(mode="json") for s in trace.recalled_sql_examples],
        "team_memory_loaded": trace.team_memory_loaded,
        "team_memory_chars": trace.team_memory_chars,
        "doc_db_conflicts": list(trace.doc_db_conflicts),
        "query_plan": trace.query_plan.model_dump(mode="json") if trace.query_plan else None,
        "golden_hits": [g.model_dump(mode="json") for g in trace.golden_hits],
        "warnings": list(trace.warnings),
        "deep_trace": trace.deep_trace.model_dump(mode="json") if trace.deep_trace else None,
        "project_id": trace.project_id,
        "pack_hash": trace.pack_hash,
        "schema_fingerprint": trace.schema_fingerprint,
        "db_degraded_reason": trace.db_degraded_reason,
    }


def seed_seen_chunk_keys(chunks: list[RetrievedChunkRef]) -> set[str]:
    """根据首轮检索结果初始化片段去重键集合。"""
    return {chunk.parent_id or f"{chunk.doc_id}:{chunk.heading_path}" for chunk in chunks}


def absorb_tool_evidence(
    tool_name: str,
    payload: dict[str, Any],
    trace: ChatTrace,
    seen_chunk_keys: set[str],
    min_chunk_score: float = 0.0,
) -> int:
    """从工具返回值提取有效新证据并统一分配连续 [1]..[N] 编号，返回新增有效条数。"""
    if tool_name == TOOL_SEARCH_GAME_DOCS:
        return _absorb_search_chunks(payload, trace, seen_chunk_keys, min_chunk_score=min_chunk_score)
    if tool_name == TOOL_SEARCH_GOLDEN_QA:
        return _absorb_golden_hits(payload, trace)
    if tool_name == TOOL_READ_DOC_SECTION and payload.get("text"):
        return _append_read_section_chunk(payload, trace, seen_chunk_keys)
    if tool_name in DB_TOOL_NAMES or tool_name.startswith(f"{MCP_DOMAIN_DB}."):
        return _absorb_db_evidence(tool_name, payload, trace)
    return 0


def _absorb_db_evidence(tool_name: str, payload: dict[str, Any], trace: ChatTrace) -> int:
    """将 db.* 工具返回结果结构化存入 trace.db_evidence，返回新增条数。"""
    if not isinstance(payload, dict) or not payload:
        return 0
    rows = payload.get("rows") if isinstance(payload.get("rows"), list) else []
    preview_rows = rows[:DEFAULT_DB_EVIDENCE_MAX_ROWS_PREVIEW]
    raw_cols = payload.get("columns") if isinstance(payload.get("columns"), list) else []
    col_names = [
        str(c.get("name") or "") if isinstance(c, dict) else str(c)
        for c in raw_cols
    ]
    item = DBEvidenceItem(
        index=len(trace.db_evidence) + 1,
        tool_name=tool_name,
        summary=summarize_tool_payload(payload),
        schema_name=str(payload.get("schema_name") or ""),
        table_name=str(payload.get("table_name") or ""),
        sql=str(payload.get("guarded_sql") or payload.get("sql") or ""),
        columns=col_names,
        rows=preview_rows,
        row_count=int(payload.get("row_count") or len(rows)),
        truncated=bool(payload.get("truncated_rows") or payload.get("truncated_by_bytes")),
        raw_preview=json.dumps(payload, ensure_ascii=False)[:_DB_PREVIEW_MAX_CHARS],
    )
    trace.db_evidence.append(item)
    return 1


def _absorb_search_chunks(
    payload: dict[str, Any],
    trace: ChatTrace,
    seen_chunk_keys: set[str],
    min_chunk_score: float = 0.0,
) -> int:
    """将 doc.search_game_docs 返回的有效片段去重并追加到证据池。"""
    added = 0
    for chunk in parse_chunks(payload.get("chunks") or []):
        if not is_chunk_above_rerank_threshold(chunk, min_chunk_score):
            trace.filtered_low_score_chunks += 1
            continue
        key = chunk.parent_id or f"{chunk.doc_id}:{chunk.heading_path}"
        if key in seen_chunk_keys:
            continue
        seen_chunk_keys.add(key)
        chunk.index = len(trace.chunks) + 1
        trace.chunks.append(chunk)
        trace.top1_score = max(trace.top1_score, chunk.score)
        added += 1
    trace.expand_mode = str(payload.get("expand_mode") or trace.expand_mode)
    for warning in payload.get("warnings") or []:
        text = str(warning).strip()
        if text and text not in trace.warnings:
            trace.warnings.append(text)
    return added


def _absorb_golden_hits(payload: dict[str, Any], trace: ChatTrace) -> int:
    """将 doc.search_golden_qa 返回的错题去重追加到轨迹，返回新增条数。"""
    added = 0
    existing_ids = {g.qa_id for g in trace.golden_hits}
    for hit in parse_golden_hits(payload.get("hits") or []):
        if hit.qa_id not in existing_ids:
            existing_ids.add(hit.qa_id)
            trace.golden_hits.append(hit)
            added += 1
    return added


def _append_read_section_chunk(
    payload: dict[str, Any],
    trace: ChatTrace,
    seen_chunk_keys: set[str],
) -> int:
    """将 doc.read_doc_section 读取的原文纳入编号证据池，返回新增条数。"""
    parent_id = str(payload.get("parent_id") or "")
    doc_id = str(payload.get("doc_id") or "")
    heading = str(payload.get("heading_path") or "")
    key = parent_id or f"{doc_id}:{heading}"
    if key in seen_chunk_keys:
        return 0
    seen_chunk_keys.add(key)
    trace.chunks.append(
        RetrievedChunkRef(
            index=len(trace.chunks) + 1,
            doc_id=doc_id,
            doc_hash=str(payload.get("doc_hash") or ""),
            parent_id=parent_id,
            heading_path=heading,
            score=1.0,
            expanded_text=str(payload.get("text") or ""),
        )
    )
    return 1


def format_tool_observation(
    tool_name: str,
    payload: dict[str, Any],
    trace: ChatTrace,
) -> str:
    """把工具输出包装成带有全局 [n] 编号的观察结果返回给 Agent。"""
    if tool_name in (TOOL_SEARCH_GAME_DOCS, TOOL_READ_DOC_SECTION):
        return json.dumps(
            {
                "summary": summarize_tool_payload(payload),
                "numbered_evidence": format_chunks_block(trace.chunks),
            },
            ensure_ascii=False,
        )
    return json.dumps(payload, ensure_ascii=False)


def build_clarify_sse_events(
    plan: QueryPlan,
    trace: ChatTrace,
    start_perf: float,
) -> list[tuple[str, dict[str, Any]]]:
    """构造需要用户补充关键实体时的直接澄清 SSE 事件序列。"""
    trace.deep_trace = DeepTraceSummary(stop_reason=DEEP_STOP_REASON_CLARIFY)
    trace.ttft_ms = elapsed_ms(start_perf)
    trace.total_ms = trace.ttft_ms
    resp = ChatResponse(answer=plan.clarify_question, reasoning="", trace=trace)
    return [
        ("trace_init", build_trace_init_payload(trace)),
        ("status", {"stage": "clarify", "message": "关键实体缺失，等待用户补充信息"}),
        ("text_delta", {"delta": plan.clarify_question}),
        ("done", resp.model_dump(mode="json")),
    ]


def build_retrieval_refusal_sse_events(
    trace: ChatTrace,
    start_perf: float,
    emit_trace_init: bool,
    reasoning: str = "",
) -> list[tuple[str, dict[str, Any]]]:
    """构造检索层硬拒答 SSE 事件序列（0 LLM 成本）。"""
    trace.refusal_stage = RefusalStage.RETRIEVAL
    trace.total_ms = elapsed_ms(start_perf)
    events: list[tuple[str, dict[str, Any]]] = []
    if emit_trace_init:
        events.append(("trace_init", build_trace_init_payload(trace)))
    events.append(("status", {"stage": "refusal", "message": "检索置信度不足，已触发检索层硬拒答"}))
    events.append(("text_delta", {"delta": STANDARD_RETRIEVAL_REFUSAL_TEXT}))
    resp = ChatResponse(answer=STANDARD_RETRIEVAL_REFUSAL_TEXT, reasoning=reasoning, trace=trace)
    events.append(("done", resp.model_dump(mode="json")))
    return events


def build_golden_direct_sse_events(
    hit_index: int,
    hit: GoldenQAHitRef,
    trace: ChatTrace,
    start_perf: float,
) -> list[tuple[str, dict[str, Any]]]:
    """构造高置信度 Golden QA 短路直出 SSE 事件序列（0 LLM 成本）。"""
    trace.fast_path = FAST_PATH_GOLDEN_QA_DIRECT
    trace.ttft_ms = elapsed_ms(start_perf)
    trace.total_ms = trace.ttft_ms
    if trace.deep_trace is not None:
        trace.deep_trace.stop_reason = FAST_PATH_GOLDEN_QA_DIRECT
    cite_tag = f"[G{hit_index}]"
    base_answer = hit.verified_answer.strip()
    answer = base_answer if cite_tag in base_answer else f"{base_answer} {cite_tag}"
    resp = ChatResponse(answer=answer, reasoning="", trace=trace)
    return [
        ("trace_init", build_trace_init_payload(trace)),
        (
            "status",
            {
                "stage": "fast_path",
                "fast_path": FAST_PATH_GOLDEN_QA_DIRECT,
                "message": "命中高置信度官方核定口径（Golden QA），已跳过大模型直接返回",
            },
        ),
        ("text_delta", {"delta": answer}),
        ("done", resp.model_dump(mode="json")),
    ]
