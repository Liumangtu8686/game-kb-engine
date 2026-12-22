"""溯源角标解析、越界幻觉拦截、等价单位数值核对与生成层语义拒答识别。"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from engine.config import QueryIntent, RefusalStage
from engine.conflict_checker.checker import (
    detect_doc_db_conflicts,
    has_explicit_doc_db_conflict_notice,
)
from engine.conflict_checker.unit_normalizer import (
    are_quantities_equivalent,
    infer_column_unit,
)
from engine.orchestration.refusal_phrases import (
    BOILERPLATE_PREAMBLE_PHRASES,
    CONFLICT_COMPARISON_MARKERS,
    CORE_MISSING_CONCLUSION_PHRASES,
    LEADING_CORE_MISSING_PHRASES,
    STRONG_REFUSAL_PHRASES,
    WEAK_REFUSAL_PHRASES,
    merge_refusal_phrases,
)
from engine.orchestration.trace_utils import elapsed_ms, is_chunk_above_rerank_threshold
from engine.pack_loader import EvidencePolicy, ProjectContext
from engine.schemas import (
    ChatResponse,
    ChatTrace,
    CitationItem,
    CitedImageRef,
    DBEvidenceItem,
    RetrievedChunkRef,
)

_CITATION_PATTERN = re.compile(r"`\[(\d+)\]`|\[(\d+)\](?!\()")
_DB_CITATION_PATTERN = re.compile(r"`\[DB(\d+)\]`|\[DB(\d+)\](?!\()")
_MARKDOWN_IMAGE_PATTERN = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
_ALL_CITATION_PATTERN = re.compile(r"`?\[(?:G|DB)?\d+\]`?(?!\()")
_TABLE_SEPARATOR_PATTERN = re.compile(r"\|[\s:-]*-{3,}[\s:-]*\|")
_LIST_PREFIX_PATTERN = re.compile(r"^(?:#{1,6}\s*\d+[\.\、]?|\d+[\.\、\)])\s*")
_BASE_CORE_UNITS: tuple[str, ...] = (
    "万分比", "千分比", "人民币分", "毫秒", "小时", "分钟",
    "%", "％", "‰", "点", "天", "时", "分", "秒", "级", "层", "次", "个",
    "名", "位", "张", "把", "元", "钻", "钻石", "金币", "倍", "折", "米", "格", "人", "轮", "步", "周", "月", "年",
)

_SHORT_REFUSAL_MAX_CHARS = 240
_LEADING_WINDOW_CHARS = 140
_MIN_TABLE_CITATIONS = 2
_MIN_SUBSTANTIVE_CITED_LINES = 2

# 兼容旧测试与外部引用
SEMANTIC_REFUSAL_MARKERS = STRONG_REFUSAL_PHRASES


@dataclass
class CitationValidationResult:
    """角标校验、越界清洗与数值核对输出。"""

    cleaned_text: str
    citations: list[CitationItem] = field(default_factory=list)
    invalid_citations: list[int] = field(default_factory=list)
    out_of_range_citations: int = 0
    ungrounded_numbers: list[str] = field(default_factory=list)


def _build_core_number_pattern(project_context: ProjectContext | None) -> re.Pattern[str]:
    units: list[str] = list(_BASE_CORE_UNITS)
    if project_context is not None:
        units.extend(project_context.project.currencies)
        units.extend(project_context.evidence_policy.currency_symbols)
        units.extend(spec.symbol for spec in project_context.evidence_policy.unit_scales.values())
    dedup = sorted({u.strip() for u in units if u and u.strip()}, key=len, reverse=True)
    escaped = "|".join(re.escape(u) for u in dedup)
    return re.compile(rf"(?<![A-Za-z0-9_.])(\d+(?:,\d{{3}})*(?:\.\d+)?)\s*({escaped})")


def _normalize_numeric_text(text: str) -> str:
    """归一化千分位逗号与全角百分号，便于数值字面核对。"""
    return re.sub(r"(?<=\d),(?=\d{3}\b)", "", text).replace("％", "%")


def _extract_core_numbers(
    sentence: str,
    pattern: re.Pattern[str],
) -> list[tuple[str, str, str]]:
    """从带角标句中提取核心数值，返回 (展示文本, 归一化数字, 单位) 列表。"""
    without_citations = _ALL_CITATION_PATTERN.sub("", sentence).strip()
    without_prefix = _LIST_PREFIX_PATTERN.sub("", without_citations)
    items: list[tuple[str, str, str]] = []
    for match in pattern.finditer(without_prefix):
        raw_token = match.group(0).strip()
        num_str = match.group(1).replace(",", "")
        unit_str = (match.group(2) or "").replace("％", "%")
        items.append((raw_token, num_str, unit_str))
    return items


def _number_in_source(num_str: str, normalized_source: str) -> bool:
    """检查数字字面是否出现在归一化后的引用原文中。"""
    return bool(re.search(rf"(?<!\d){re.escape(num_str)}(?!\d)", normalized_source))


def _serialize_db_evidence_source(item: DBEvidenceItem) -> str:
    """将单条 DB 证据序列化为可供数值字面核对的文本源。"""
    parts = [item.summary, item.raw_preview]
    for row in item.rows:
        if isinstance(row, dict):
            parts.append(" ".join(f"{k}={v}" for k, v in row.items()))
    return "\n".join(p for p in parts if p)


def _extract_source_quantities(
    doc_texts: list[str],
    db_items: list[DBEvidenceItem],
    pattern: re.Pattern[str],
    project_context: ProjectContext | None,
) -> list[tuple[float, str]]:
    """从引用的文档与 DB 行记录提取 (数值, 推断单位) 候选池，用于等价单位换算核对。"""
    quantities: list[tuple[float, str]] = []
    for text in doc_texts:
        norm_text = _normalize_numeric_text(text)
        for match in pattern.finditer(norm_text):
            quantities.append((float(match.group(1).replace(",", "")), (match.group(2) or "").replace("％", "%")))

    for item in db_items:
        for row in item.rows:
            if not isinstance(row, dict):
                continue
            for col, val in row.items():
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    continue
                unit = infer_column_unit(str(col))
                quantities.append((float(val), unit))
    return quantities


def _is_unit_equivalent_to_sources(
    num_str: str,
    unit_str: str,
    source_quantities: list[tuple[float, str]],
    project_context: ProjectContext | None,
) -> bool:
    tolerance = project_context.evidence_policy.conflict_tolerance if project_context else 1e-6
    for src_val, src_unit in source_quantities:
        if not src_unit:
            continue
        if are_quantities_equivalent(
            num_str,
            unit_str,
            src_val,
            src_unit,
            tolerance=tolerance,
            project_context=project_context,
        ):
            return True
    return False


def _find_ungrounded_numbers(
    text: str,
    chunk_by_index: dict[int, RetrievedChunkRef],
    db_by_index: dict[int, DBEvidenceItem] | None = None,
    project_context: ProjectContext | None = None,
) -> list[str]:
    """核对带角标句中的核心数值是否落盘于对应 [n] 文档或 [DBm] 数据库证据（支持等价单位换算）。"""
    db_map = db_by_index or {}
    pattern = _build_core_number_pattern(project_context)
    ungrounded: list[str] = []
    seen: set[str] = set()
    for segment in re.split(r"[。！？\n]+", text):
        if not segment.strip() or _TABLE_SEPARATOR_PATTERN.search(segment):
            continue
        cited_doc_ids = [int(m.group(1) or m.group(2)) for m in _CITATION_PATTERN.finditer(segment)]
        cited_db_ids = [int(m.group(1) or m.group(2)) for m in _DB_CITATION_PATTERN.finditer(segment)]
        doc_texts = [chunk_by_index[idx].expanded_text for idx in cited_doc_ids if idx in chunk_by_index]
        db_items = [db_map[idx] for idx in cited_db_ids if idx in db_map]
        sources = list(doc_texts)
        sources.extend(_serialize_db_evidence_source(item) for item in db_items)
        if not sources:
            continue
        normalized_source = _normalize_numeric_text("\n".join(sources))
        source_quantities = _extract_source_quantities(doc_texts, db_items, pattern, project_context)
        for raw_token, num_str, unit_str in _extract_core_numbers(segment, pattern):
            if _number_in_source(num_str, normalized_source):
                continue
            if _is_unit_equivalent_to_sources(num_str, unit_str, source_quantities, project_context):
                continue
            if raw_token not in seen:
                seen.add(raw_token)
                ungrounded.append(raw_token)
    return ungrounded


def validate_and_extract_citations(
    text: str,
    chunks: list[RetrievedChunkRef],
    db_evidence: list[DBEvidenceItem] | None = None,
    project_context: ProjectContext | None = None,
) -> CitationValidationResult:
    """解析 [n] / `[n]` 角标，剥离越界编号并结合文档与 DB 真值核对核心数值。"""
    chunk_by_index = {chunk.index: chunk for chunk in chunks}
    db_by_index = {item.index: item for item in (db_evidence or [])}
    seen_valid: set[int] = set()
    seen_invalid: set[int] = set()
    citations: list[CitationItem] = []
    invalid_citations: list[int] = []
    out_of_range_count = 0

    def _replace_match(match: re.Match[str]) -> str:
        nonlocal out_of_range_count
        idx = int(match.group(1) or match.group(2))
        chunk = chunk_by_index.get(idx)
        if chunk is not None:
            if idx not in seen_valid:
                seen_valid.add(idx)
                citations.append(
                    CitationItem(
                        index=chunk.index,
                        doc_id=chunk.doc_id,
                        doc_hash=chunk.doc_hash,
                        parent_id=chunk.parent_id,
                        heading_path=chunk.heading_path,
                        score=chunk.score,
                    )
                )
            return match.group(0)
        out_of_range_count += 1
        if idx not in seen_invalid:
            seen_invalid.add(idx)
            invalid_citations.append(idx)
        return ""

    cleaned_text = _CITATION_PATTERN.sub(_replace_match, text)
    ungrounded_numbers = _find_ungrounded_numbers(
        cleaned_text,
        chunk_by_index,
        db_by_index=db_by_index,
        project_context=project_context,
    )
    return CitationValidationResult(
        cleaned_text=cleaned_text,
        citations=citations,
        invalid_citations=invalid_citations,
        out_of_range_citations=out_of_range_count,
        ungrounded_numbers=ungrounded_numbers,
    )


def extract_cited_images(
    citations: list[CitationItem],
    chunks: list[RetrievedChunkRef],
    rerank_min_score: float = 0.0,
) -> list[CitedImageRef]:
    """仅提取最终回答正文实际引用 [n] 且通过精排阈值的片段配图（按 doc_id+url 去重）。"""
    cited_indices = [c.index for c in citations]
    if not cited_indices:
        return []
    chunk_by_index = {c.index: c for c in chunks}
    seen: set[tuple[str, str]] = set()
    images: list[CitedImageRef] = []
    for idx in cited_indices:
        chunk = chunk_by_index.get(idx)
        if chunk is None or not is_chunk_above_rerank_threshold(chunk, rerank_min_score):
            continue
        for match in _MARKDOWN_IMAGE_PATTERN.finditer(chunk.expanded_text or ""):
            alt = (match.group(1) or "").strip() or "文档配图"
            raw_url = (match.group(2) or "").strip()
            if not raw_url:
                continue
            dedup_key = (chunk.doc_id, raw_url)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            images.append(
                CitedImageRef(
                    chunk_index=chunk.index,
                    doc_id=chunk.doc_id,
                    alt=alt,
                    raw_url=raw_url,
                )
            )
    return images


def has_conflict_comparison(answer: str) -> bool:
    """判断回答是否包含明确的跨文档冲突对比标记或结构化多文档对比表格。"""
    if any(marker in answer for marker in CONFLICT_COMPARISON_MARKERS):
        return True
    if _TABLE_SEPARATOR_PATTERN.search(answer):
        citation_count = len(_CITATION_PATTERN.findall(answer))
        if citation_count >= _MIN_TABLE_CITATIONS or len(answer.strip()) > _SHORT_REFUSAL_MAX_CHARS:
            return True
    return False


def _sentence_has_refusal_phrase(
    sentence_lower: str,
    strong_phrases: tuple[str, ...],
    weak_phrases: tuple[str, ...],
) -> bool:
    """判断单句是否包含拒答/缺失结论关键词。"""
    return any(
        phrase in sentence_lower
        for phrase in (
            *CORE_MISSING_CONCLUSION_PHRASES,
            *LEADING_CORE_MISSING_PHRASES,
            *strong_phrases,
            *weak_phrases,
        )
    )


def _has_substantive_leading_answer(
    answer: str,
    strong_phrases: tuple[str, ...],
    weak_phrases: tuple[str, ...],
) -> bool:
    """判断回答是否已用带溯源角标的非拒答结论实质性作答，避免尾部补充说明误伤。"""
    sentences = [s.strip() for s in re.split(r"[。！？\n]+", answer.strip()) if s.strip()]
    if not sentences:
        return False
    first = sentences[0]
    first_lower = first.lower()
    if _sentence_has_refusal_phrase(first_lower, strong_phrases, weak_phrases):
        return False
    if any(phrase in first_lower for phrase in BOILERPLATE_PREAMBLE_PHRASES):
        return False
    if _ALL_CITATION_PATTERN.search(first):
        return True
    cited_substantive = sum(
        1
        for seg in sentences
        if _ALL_CITATION_PATTERN.search(seg)
        and not _sentence_has_refusal_phrase(seg.lower(), strong_phrases, weak_phrases)
        and not any(phrase in seg.lower() for phrase in BOILERPLATE_PREAMBLE_PHRASES)
    )
    return cited_substantive >= _MIN_SUBSTANTIVE_CITED_LINES


def detect_generation_refusal(
    answer: str,
    evidence_policy: EvidencePolicy | None = None,
) -> bool:
    """判断生成文本是否触发了生成层语义拒答兜底（orchestrator 与 eval 共用统一短语表）。"""
    normalized = answer.strip().lower()
    if not normalized:
        return True
    strong_phrases, weak_phrases = merge_refusal_phrases(evidence_policy)
    if _has_substantive_leading_answer(answer, strong_phrases, weak_phrases):
        return False
    leading = normalized[:_LEADING_WINDOW_CHARS]
    if any(phrase in normalized for phrase in CORE_MISSING_CONCLUSION_PHRASES):
        return True
    if any(phrase in leading for phrase in LEADING_CORE_MISSING_PHRASES):
        return True
    if has_conflict_comparison(answer):
        return False
    if any(phrase in normalized for phrase in strong_phrases):
        return True
    if any(phrase in leading for phrase in weak_phrases):
        return True
    if len(normalized) <= _SHORT_REFUSAL_MAX_CHARS and any(
        phrase in normalized for phrase in weak_phrases
    ):
        return True
    return False


def finalize_chat_response(
    raw_answer: str,
    full_reasoning: str,
    trace: ChatTrace,
    start_perf: float,
    rerank_min_score: float,
    project_context: ProjectContext | None = None,
) -> ChatResponse:
    """执行溯源角标清洗、文档-数据库冲突核对、数值核对告警与生成层拒答标注，返回最终 ChatResponse。"""
    if trace.intent == QueryIntent.TRANSFORM_PREVIOUS:
        trace.total_ms = elapsed_ms(start_perf)
        return ChatResponse(answer=raw_answer.strip(), reasoning=full_reasoning, trace=trace)

    cit_res = validate_and_extract_citations(
        raw_answer,
        trace.chunks,
        db_evidence=trace.db_evidence,
        project_context=project_context,
    )
    trace.citations = cit_res.citations
    trace.invalid_citations = cit_res.invalid_citations
    trace.out_of_range_citations = cit_res.out_of_range_citations
    trace.ungrounded_numbers = cit_res.ungrounded_numbers
    trace.cited_images = extract_cited_images(trace.citations, trace.chunks, rerank_min_score)

    final_answer = cit_res.cleaned_text
    conflicts = detect_doc_db_conflicts(trace.chunks, trace.db_evidence, project_context=project_context)
    trace.doc_db_conflicts = [c.format_notice() for c in conflicts]
    if conflicts and not has_explicit_doc_db_conflict_notice(final_answer):
        notices = "\n".join(f"> {msg}" for msg in trace.doc_db_conflicts)
        final_answer = f"{final_answer.rstrip()}\n\n{notices}"

    policy = project_context.evidence_policy if project_context is not None else None
    if trace.refusal_stage == RefusalStage.NONE and detect_generation_refusal(final_answer, evidence_policy=policy):
        trace.refusal_stage = RefusalStage.GENERATION
    if trace.deep_trace is not None:
        trace.deep_trace.final_refusal_stage = trace.refusal_stage
        trace.deep_trace.citation_count = len(trace.citations)
        trace.deep_trace.invalid_citation_count = len(trace.invalid_citations)
    if cit_res.ungrounded_numbers:
        joined = "、".join(cit_res.ungrounded_numbers)
        final_answer = (
            f"{final_answer.rstrip()}\n\n"
            f"> ⚠️ 数值核对提示：回答中的数值（{joined}）未在对应引用片段原文中直接匹配到，请人工核对原文口径。"
        )
    trace.total_ms = elapsed_ms(start_perf)
    return ChatResponse(answer=final_answer, reasoning=full_reasoning, trace=trace)
