"""端到端评测指标计算模块（双层拒答、溯源合规、分桶 KPI 与基线对比）。"""
from __future__ import annotations

from engine.config import ExpectedBehavior, RefusalStage, SCORE_ROUND_DECIMALS
from engine.eval.constants import (
    BUCKET_CROSS_DOC_CONFLICT,
    BUCKET_TBD_AND_UNANSWERABLE,
)
from engine.eval.judge import JudgeScore
from engine.orchestration.citations import detect_generation_refusal
from engine.schemas import (
    ChatResponse,
    EvalBucketMetrics,
    EvalDatasetItem,
    EvalDeltaMetrics,
    EvalItemResult,
    EvalReport,
    EvalSummaryMetrics,
)


def _round_metric(value: float) -> float:
    """统一指标小数位精度。"""
    return round(value, SCORE_ROUND_DECIMALS)


def _safe_rate(numerator: int, denominator: int) -> float:
    """安全计算比率，分母为 0 时返回 0.0。"""
    if denominator <= 0:
        return 0.0
    return _round_metric(numerator / denominator)


def _safe_avg(values: list[float]) -> float | None:
    """安全计算可空指标均值。"""
    if not values:
        return None
    return _round_metric(sum(values) / len(values))


def is_predicted_refusal(answer: str, refusal_stage: RefusalStage) -> bool:
    """判断回答是否触发了检索硬拒答或生成层语义拒答/待定声明。"""
    if refusal_stage == RefusalStage.RETRIEVAL:
        return True
    if refusal_stage == RefusalStage.GENERATION:
        return True
    return detect_generation_refusal(answer)


def _compute_item_citation_valid_rate(
    valid_count: int,
    invalid_count: int,
    predicted_refused: bool,
    has_chunks: bool,
) -> float:
    """计算单题角标有效率。"""
    total_cited = valid_count + invalid_count
    if total_cited > 0:
        return _round_metric(valid_count / total_cited)
    if predicted_refused or not has_chunks:
        return 1.0
    return 0.0


def score_eval_item(
    item: EvalDatasetItem,
    response: ChatResponse,
    judge_score: JudgeScore | None = None,
) -> EvalItemResult:
    """将单题 ChatResponse 转换为带各项判定的 EvalItemResult。"""
    trace = response.trace
    predicted_refused = is_predicted_refusal(response.answer, trace.refusal_stage)
    should_refuse = item.is_unanswerable or item.expected_behavior in {
        ExpectedBehavior.REFUSE,
        ExpectedBehavior.STATE_TBD_OR_RESERVED,
    }
    refusal_correct = predicted_refused == should_refuse
    valid_count = len(trace.citations)
    invalid_count = len(trace.invalid_citations)
    citation_valid_rate = _compute_item_citation_valid_rate(
        valid_count=valid_count,
        invalid_count=invalid_count,
        predicted_refused=predicted_refused,
        has_chunks=bool(trace.chunks),
    )

    return EvalItemResult(
        id=item.id,
        category=item.category,
        difficulty=item.difficulty,
        question=item.question,
        is_unanswerable=item.is_unanswerable,
        expected_behavior=item.expected_behavior,
        answer=response.answer,
        refusal_stage=trace.refusal_stage,
        predicted_refused=predicted_refused,
        refusal_correct=refusal_correct,
        citation_valid_rate=citation_valid_rate,
        invalid_citations=list(trace.invalid_citations),
        has_citations=valid_count > 0,
        top1_score=trace.top1_score,
        retrieval_ms=trace.retrieval_ms,
        ttft_ms=trace.ttft_ms,
        total_ms=trace.total_ms,
        usage=trace.usage,
        judge_faithfulness=judge_score.faithfulness if judge_score else None,
        judge_coverage=judge_score.coverage if judge_score else None,
        judge_reason=judge_score.reason if judge_score else "",
        chunks=list(trace.chunks),
        golden_hits=list(trace.golden_hits),
    )


def _is_citation_compliant(item: EvalItemResult) -> bool:
    """判定非拒答且有参考文档的回答是否满足溯源合规。"""
    return item.has_citations and not item.invalid_citations


def _compute_bucket_metrics(bucket_name: str, items: list[EvalItemResult]) -> EvalBucketMetrics:
    """计算单个分桶（如 cross_doc_conflict / tbd_and_unanswerable）的 KPI。"""
    valid_items = [item for item in items if not item.error]
    refusal_ok = sum(1 for item in valid_items if item.refusal_correct)
    non_refused = [item for item in valid_items if not item.predicted_refused and item.chunks]
    citation_ok = sum(1 for item in non_refused if _is_citation_compliant(item))
    faith_vals = [item.judge_faithfulness for item in valid_items if item.judge_faithfulness is not None]
    cov_vals = [item.judge_coverage for item in valid_items if item.judge_coverage is not None]

    return EvalBucketMetrics(
        bucket=bucket_name,
        count=len(items),
        refusal_accuracy=_safe_rate(refusal_ok, len(valid_items)),
        citation_compliance_rate=_safe_rate(citation_ok, len(non_refused)),
        avg_faithfulness=_safe_avg(faith_vals),
        avg_coverage=_safe_avg(cov_vals),
    )


def _compute_refusal_rates(valid_items: list[EvalItemResult]) -> tuple[float, float, float, float]:
    """计算硬拒答、语义拒答、总拒答准确率与可答题误拒率。"""
    hard_items = [i for i in valid_items if i.expected_behavior == ExpectedBehavior.REFUSE]
    semantic_items = [
        i for i in valid_items if i.expected_behavior == ExpectedBehavior.STATE_TBD_OR_RESERVED
    ]
    unans_items = [
        i
        for i in valid_items
        if i.is_unanswerable
        or i.expected_behavior in {ExpectedBehavior.REFUSE, ExpectedBehavior.STATE_TBD_OR_RESERVED}
    ]
    answerable_items = [i for i in valid_items if i not in unans_items]

    hard_acc = _safe_rate(sum(1 for i in hard_items if i.predicted_refused), len(hard_items))
    semantic_acc = _safe_rate(
        sum(1 for i in semantic_items if i.predicted_refused), len(semantic_items)
    )
    overall_acc = _safe_rate(sum(1 for i in unans_items if i.predicted_refused), len(unans_items))
    false_refusal = _safe_rate(
        sum(1 for i in answerable_items if i.predicted_refused), len(answerable_items)
    )
    return hard_acc, semantic_acc, overall_acc, false_refusal


def compute_summary_metrics(
    items: list[EvalItemResult],
    total_items: int | None = None,
) -> EvalSummaryMetrics:
    """聚合全部评测明细并输出 EvalSummaryMetrics。"""
    valid_items = [item for item in items if not item.error]
    error_count = len(items) - len(valid_items)
    hard_acc, semantic_acc, overall_acc, false_refusal = _compute_refusal_rates(valid_items)

    non_refused = [i for i in valid_items if not i.predicted_refused]
    cite_candidates = [i for i in non_refused if i.chunks]
    citation_ok = sum(1 for i in cite_candidates if _is_citation_compliant(i))
    hallucinated = sum(1 for i in non_refused if i.invalid_citations)

    faith_vals = [i.judge_faithfulness for i in valid_items if i.judge_faithfulness is not None]
    cov_vals = [i.judge_coverage for i in valid_items if i.judge_coverage is not None]

    conflict_items = [i for i in items if i.category == BUCKET_CROSS_DOC_CONFLICT]
    tbd_items = [i for i in items if i.category == BUCKET_TBD_AND_UNANSWERABLE]

    return EvalSummaryMetrics(
        total_items=total_items if total_items is not None else len(items),
        completed_items=len(items),
        error_count=error_count,
        hard_refusal_accuracy=hard_acc,
        semantic_refusal_accuracy=semantic_acc,
        overall_refusal_accuracy=overall_acc,
        false_refusal_rate=false_refusal,
        citation_compliance_rate=_safe_rate(citation_ok, len(cite_candidates)),
        citation_hallucination_rate=_safe_rate(hallucinated, len(non_refused)),
        avg_faithfulness=_safe_avg(faith_vals),
        avg_coverage=_safe_avg(cov_vals),
        avg_retrieval_ms=_safe_avg([float(i.retrieval_ms) for i in valid_items]) or 0.0,
        avg_ttft_ms=_safe_avg([float(i.ttft_ms) for i in valid_items]) or 0.0,
        avg_total_ms=_safe_avg([float(i.total_ms) for i in valid_items]) or 0.0,
        total_prompt_tokens=sum(i.usage.prompt_tokens for i in valid_items),
        total_completion_tokens=sum(i.usage.completion_tokens for i in valid_items),
        buckets=[
            _compute_bucket_metrics(BUCKET_CROSS_DOC_CONFLICT, conflict_items),
            _compute_bucket_metrics(BUCKET_TBD_AND_UNANSWERABLE, tbd_items),
        ],
    )


def _optional_delta(target_val: float | None, baseline_val: float | None) -> float | None:
    """计算可空指标差值。"""
    if target_val is None or baseline_val is None:
        return None
    return _round_metric(target_val - baseline_val)


def compute_delta_metrics(baseline: EvalReport, target: EvalReport) -> EvalDeltaMetrics:
    """计算 target 相对 baseline 的 KPI 变化量（target - baseline）。"""
    b = baseline.summary
    t = target.summary
    b_total_tokens = b.total_prompt_tokens + b.total_completion_tokens
    t_total_tokens = t.total_prompt_tokens + t.total_completion_tokens
    return EvalDeltaMetrics(
        baseline_run_id=baseline.run_id,
        target_run_id=target.run_id,
        overall_refusal_accuracy_delta=_round_metric(
            t.overall_refusal_accuracy - b.overall_refusal_accuracy
        ),
        false_refusal_rate_delta=_round_metric(t.false_refusal_rate - b.false_refusal_rate),
        citation_compliance_rate_delta=_round_metric(
            t.citation_compliance_rate - b.citation_compliance_rate
        ),
        citation_hallucination_rate_delta=_round_metric(
            t.citation_hallucination_rate - b.citation_hallucination_rate
        ),
        avg_retrieval_ms_delta=_round_metric(t.avg_retrieval_ms - b.avg_retrieval_ms),
        avg_ttft_ms_delta=_round_metric(t.avg_ttft_ms - b.avg_ttft_ms),
        avg_total_ms_delta=_round_metric(t.avg_total_ms - b.avg_total_ms),
        total_tokens_delta=t_total_tokens - b_total_tokens,
        total_prompt_tokens_delta=t.total_prompt_tokens - b.total_prompt_tokens,
        total_completion_tokens_delta=t.total_completion_tokens - b.total_completion_tokens,
        avg_faithfulness_delta=_optional_delta(t.avg_faithfulness, b.avg_faithfulness),
        avg_coverage_delta=_optional_delta(t.avg_coverage, b.avg_coverage),
    )
