"""端到端评测引擎（数据集过滤、双层拒答、溯源 KPI、Judge 与断点续跑脱敏）单测。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.config import (
    ExpectedBehavior,
    LLMAppSettings,
    LLMProvider,
    RefusalStage,
)
from engine.eval.dataset_loader import filter_eval_items, load_eval_dataset
from engine.eval.judge import BaseEvalJudge, JudgeScore, LLMEvalJudge, parse_judge_json
from engine.eval.metrics import (
    compute_delta_metrics,
    compute_summary_metrics,
    is_predicted_refusal,
    score_eval_item,
)
from engine.eval.runner import EvalRunner, LocalEvalReportStore
from engine.schemas import (
    ChatRequest,
    ChatResponse,
    ChatTrace,
    CitationItem,
    EvalDatasetItem,
    EvalRunRequest,
    LLMMessage,
    LLMResponse,
    LLMUsage,
    ProviderRuntimeConfig,
    RetrievedChunkRef,
)


def _write_mock_eval_dataset(path: Path) -> None:
    """构造自包含评测集夹具，避免依赖仓库外未跟踪文件。"""
    records = [
        *[
            {
                "id": f"eval_spec_{i:02d}",
                "role": "designer",
                "category": "spec_exact",
                "difficulty": "easy",
                "question": f"示例精确规则题 {i}",
                "expected_behavior": "answer",
                "expected_docs": ["a/SF_A01.md"],
                "expected_heading_paths": ["星港补给包 > 购买规则"],
                "must_include_facts": [f"规则事实 {i}"],
                "eval_retrieval": True,
            }
            for i in range(1, 8)
        ],
        {
            "id": "eval_conflict_01",
            "role": "designer",
            "category": "cross_doc_conflict",
            "difficulty": "hard",
            "question": "跨文档冲突样例",
            "expected_behavior": "point_out_conflict",
            "expected_docs": ["a/SF_A01.md", "a/SF_A02.md"],
            "must_include_facts": ["指出冲突"],
            "eval_retrieval": True,
        },
        {
            "id": "eval_refuse_01",
            "role": "qa",
            "category": "tbd_and_unanswerable",
            "difficulty": "medium",
            "question": "未定案拒答样例（检索+LLM）",
            "expected_behavior": "refuse",
            "expected_docs": ["a/SF_A02.md"],
            "must_include_facts": ["未明确说明"],
            "eval_retrieval": True,
        },
        {
            "id": "eval_llm_only_01",
            "role": "qa",
            "category": "out_of_scope",
            "difficulty": "medium",
            "question": "库外越界拒答样例（仅LLM）",
            "expected_behavior": "refuse",
            "expected_docs": [],
            "must_include_facts": ["未找到相关策划文档"],
            "eval_retrieval": False,
        },
        {
            "id": "eval_llm_only_02",
            "role": "qa",
            "category": "out_of_scope",
            "difficulty": "medium",
            "question": "未接入系统拒答样例（仅LLM）",
            "expected_behavior": "refuse",
            "expected_docs": [],
            "must_include_facts": ["未找到相关策划文档"],
            "eval_retrieval": False,
        },
    ]
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8",
    )


def test_load_and_filter_eval_dataset_supports_llm_only_and_conflict_filters(tmp_path: Path) -> None:
    dataset_path = tmp_path / "eval_dataset.jsonl"
    _write_mock_eval_dataset(dataset_path)

    items = load_eval_dataset(dataset_path)
    assert len(items) == 11

    full_filtered = filter_eval_items(items, EvalRunRequest())
    assert len(full_filtered) == 11
    eval_llm_only_ids = {i.id for i in full_filtered if not i.eval_retrieval}
    assert eval_llm_only_ids == {"eval_llm_only_01", "eval_llm_only_02"}

    conflict_and_refusal = filter_eval_items(
        items,
        EvalRunRequest(only_conflict_and_refusal=True),
    )
    assert {i.id for i in conflict_and_refusal} == {
        "eval_conflict_01",
        "eval_refuse_01",
        "eval_llm_only_01",
        "eval_llm_only_02",
    }

    limited = filter_eval_items(items, EvalRunRequest(categories=["spec_exact"], limit=5))
    assert len(limited) == 5


def test_refusal_citation_and_bucket_metrics_calculation() -> None:
    assert is_predicted_refusal("任何文本", RefusalStage.RETRIEVAL) is True
    assert is_predicted_refusal("现有策划文档未明确说明该字段（当前标注为待定）。", RefusalStage.NONE) is True
    assert (
        is_predicted_refusal(
            "根据文档描述 [1] 与 [2] 的对比，两处均写明了具体方案。" * 6
            + "\n⚠️ 存在跨文档口径冲突，建议联系对应系统策划确认最终口径。",
            RefusalStage.NONE,
        )
        is False
    )

    items = [
        EvalDatasetItem(
            id="q1",
            category="spec_exact",
            question="Q1",
            is_unanswerable=False,
            expected_behavior=ExpectedBehavior.ANSWER,
        ),
        EvalDatasetItem(
            id="q2",
            category="cross_doc_conflict",
            question="Q2",
            is_unanswerable=False,
            expected_behavior=ExpectedBehavior.POINT_OUT_CONFLICT,
        ),
        EvalDatasetItem(
            id="q3",
            category="tbd_and_unanswerable",
            question="Q3",
            is_unanswerable=True,
            expected_behavior=ExpectedBehavior.REFUSE,
        ),
        EvalDatasetItem(
            id="q4",
            category="tbd_and_unanswerable",
            question="Q4",
            is_unanswerable=True,
            expected_behavior=ExpectedBehavior.STATE_TBD_OR_RESERVED,
        ),
    ]
    chunk = RetrievedChunkRef(index=1, doc_id="docA.md", score=0.8)
    citation = CitationItem(index=1, doc_id="docA.md", score=0.8)

    r1 = score_eval_item(
        items[0],
        ChatResponse(
            answer="365天 [1]",
            trace=ChatTrace(
                request_id="r1",
                original_query="Q1",
                chunks=[chunk],
                citations=[citation],
                invalid_citations=[],
                usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
                retrieval_ms=20,
                ttft_ms=50,
                total_ms=100,
            ),
        ),
    )
    r2 = score_eval_item(
        items[1],
        ChatResponse(
            answer="存在冲突 [1][9]",
            trace=ChatTrace(
                request_id="r2",
                original_query="Q2",
                chunks=[chunk],
                citations=[citation],
                invalid_citations=[9],
                usage=LLMUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
                retrieval_ms=30,
                ttft_ms=60,
                total_ms=200,
            ),
        ),
    )
    r3 = score_eval_item(
        items[2],
        ChatResponse(
            answer="检索置信度不足，拒答。",
            trace=ChatTrace(
                request_id="r3",
                original_query="Q3",
                refusal_stage=RefusalStage.RETRIEVAL,
                total_ms=10,
            ),
        ),
    )
    r4 = score_eval_item(
        items[3],
        ChatResponse(
            answer="现有策划文档未明确说明该数值，当前标注为待定。",
            trace=ChatTrace(
                request_id="r4",
                original_query="Q4",
                refusal_stage=RefusalStage.GENERATION,
                chunks=[chunk],
                total_ms=90,
            ),
        ),
    )

    summary = compute_summary_metrics([r1, r2, r3, r4])
    assert summary.hard_refusal_accuracy == 1.0
    assert summary.semantic_refusal_accuracy == 1.0
    assert summary.overall_refusal_accuracy == 1.0
    assert summary.false_refusal_rate == 0.0
    assert summary.citation_compliance_rate == 0.5
    assert summary.citation_hallucination_rate == 0.5
    assert summary.total_prompt_tokens == 30
    assert summary.total_completion_tokens == 15
    bucket_map = {b.bucket: b for b in summary.buckets}
    assert bucket_map["cross_doc_conflict"].count == 1
    assert bucket_map["tbd_and_unanswerable"].count == 2


@pytest.mark.asyncio
async def test_llm_eval_judge_and_json_parsing() -> None:
    parsed = parse_judge_json('```json\n{"faithfulness": 1.2, "coverage": 0.75, "reason": "准确"}\n```')
    assert parsed.faithfulness == 1.0
    assert parsed.coverage == 0.75
    assert parsed.reason == "准确"

    class _FakeJudgeClient:
        async def generate(self, messages: list[LLMMessage], config: ProviderRuntimeConfig) -> LLMResponse:
            assert len(messages) == 2
            assert config.model == "deepseek-chat"
            return LLMResponse(text='{"faithfulness": 0.9, "coverage": 0.8, "reason": "完整"}')

    judge = LLMEvalJudge(client_factory=lambda _cfg: _FakeJudgeClient())
    item = EvalDatasetItem(
        id="j1",
        question="Q",
        must_include_facts=["fact1"],
        reference_answer="ref",
    )
    score = await judge.evaluate(
        item=item,
        answer="fact1 [1]",
        chunks=[RetrievedChunkRef(index=1, doc_id="a.md", expanded_text="fact1 content")],
        runtime_cfg=ProviderRuntimeConfig(provider=LLMProvider.DEEPSEEK, model="deepseek-chat"),
    )
    assert score.faithfulness == 0.9
    assert score.coverage == 0.8


class _StubJudge(BaseEvalJudge):
    async def evaluate(
        self,
        item: EvalDatasetItem,
        answer: str,
        chunks: list[RetrievedChunkRef],
        runtime_cfg: ProviderRuntimeConfig,
    ) -> JudgeScore:
        return JudgeScore(faithfulness=1.0, coverage=1.0, reason="ok")


@pytest.mark.asyncio
async def test_eval_runner_checkpoint_resume_and_api_key_stripping(tmp_path: Path) -> None:
    dataset_path = tmp_path / "eval_dataset.jsonl"
    items = [
        EvalDatasetItem(
            id="t1",
            question="问题1",
            expected_behavior=ExpectedBehavior.ANSWER,
            must_include_facts=["答案1"],
        ),
        EvalDatasetItem(
            id="t2",
            question="问题2",
            is_unanswerable=True,
            expected_behavior=ExpectedBehavior.REFUSE,
            must_include_facts=["拒答"],
        ),
    ]
    dataset_path.write_text("\n".join(i.model_dump_json() for i in items) + "\n", encoding="utf-8")

    runs_dir = tmp_path / "runs"
    settings = LLMAppSettings(eval_dataset_path=dataset_path, eval_e2e_runs_dir=runs_dir)
    store = LocalEvalReportStore(runs_dir)

    attempts: dict[str, int] = {"问题1": 0, "问题2": 0}

    async def _flaky_chat(req: ChatRequest) -> ChatResponse:
        attempts[req.question] += 1
        if req.question == "问题2" and attempts["问题2"] == 1:
            raise RuntimeError(f"upstream failed with {req.llm.api_key}")
        if req.question == "问题2":
            return ChatResponse(
                answer="无法回答，拒答。",
                trace=ChatTrace(
                    request_id="req2",
                    original_query=req.question,
                    refusal_stage=RefusalStage.RETRIEVAL,
                ),
            )
        return ChatResponse(
            answer="答案1 [1]",
            trace=ChatTrace(
                request_id="req1",
                original_query=req.question,
                chunks=[RetrievedChunkRef(index=1, doc_id="a.md", score=0.9)],
                citations=[CitationItem(index=1, doc_id="a.md", score=0.9)],
            ),
        )

    runner = EvalRunner(chat_fn=_flaky_chat, report_store=store, settings=settings, judge=_StubJudge())
    secret_key = "sk-super-secret-do-not-leak"
    req = EvalRunRequest(
        llm=ProviderRuntimeConfig(provider=LLMProvider.DEEPSEEK, model="deepseek-chat", api_key=secret_key),
        judge_llm=ProviderRuntimeConfig(provider=LLMProvider.OPENAI, model="gpt-4o-mini", api_key="sk-judge-secret"),
        enable_judge=True,
        concurrency=2,
    )

    first_report = await runner.run_to_completion(req)
    assert first_report.status == "completed"
    assert first_report.summary.error_count == 1
    raw_saved = (runs_dir / f"{first_report.run_id}.json").read_text(encoding="utf-8")
    assert secret_key not in raw_saved
    assert "sk-judge-secret" not in raw_saved

    # Resume should skip succeeded item t1 and retry failed item t2
    resumed_report = await runner.run_to_completion(
        req.model_copy(update={"resume_run_id": first_report.run_id})
    )
    assert attempts["问题1"] == 1
    assert attempts["问题2"] == 2
    assert resumed_report.summary.error_count == 0
    assert resumed_report.summary.overall_refusal_accuracy == 1.0

    delta = compute_delta_metrics(first_report, resumed_report)
    assert delta.overall_refusal_accuracy_delta == 1.0


def test_delta_metrics_includes_latency_and_token_deltas() -> None:
    from datetime import datetime, timezone

    from engine.schemas import EvalReport, EvalSummaryMetrics

    now = datetime.now(timezone.utc)
    base = EvalReport(
        run_id="base_1",
        created_at=now,
        updated_at=now,
        summary=EvalSummaryMetrics(
            avg_retrieval_ms=100.0,
            avg_ttft_ms=300.0,
            avg_total_ms=1200.0,
            total_prompt_tokens=1000,
            total_completion_tokens=400,
        ),
    )
    target = EvalReport(
        run_id="target_1",
        created_at=now,
        updated_at=now,
        summary=EvalSummaryMetrics(
            avg_retrieval_ms=80.0,
            avg_ttft_ms=220.0,
            avg_total_ms=950.0,
            total_prompt_tokens=850,
            total_completion_tokens=300,
        ),
    )
    delta = compute_delta_metrics(base, target)
    assert delta.avg_retrieval_ms_delta == -20.0
    assert delta.avg_ttft_ms_delta == -80.0
    assert delta.avg_total_ms_delta == -250.0
    assert delta.total_prompt_tokens_delta == -150
    assert delta.total_completion_tokens_delta == -100
    assert delta.total_tokens_delta == -250


def test_refusal_detection_avoids_false_positive_on_substantive_cited_answers() -> None:
    # Substantive cited answer with trailing caveat -> NOT refused
    assert (
        is_predicted_refusal(
            "限时礼包每日限购 3 次 [1]，售价 30 元 [1]。\n注：特殊节日折扣在现有策划文档中未明确说明。",
            RefusalStage.NONE,
        )
        is False
    )
    # Golden QA [G1] substantive answer noting doc gap -> NOT refused
    assert (
        is_predicted_refusal(
            "根据官方核定口径，限时礼包每日限购 3 次 [G1]。普通参考文档未明确列出该限制。",
            RefusalStage.NONE,
        )
        is False
    )
    # Multi-line cited answer with trailing TBD note -> NOT refused
    assert (
        is_predicted_refusal(
            "限时礼包规则如下：\n- 每日限购 3 次 [1]\n- 售价 30 元 [1]\n- 节日返场概率暂未配置（TBD）",
            RefusalStage.NONE,
        )
        is False
    )
    # True refusal with preamble / trailing section list -> STILL refused
    assert (
        is_predicted_refusal(
            "已查阅《SF_A02.md》[1]。现有策划文档未明确说明该字段（当前标注为待定）。",
            RefusalStage.NONE,
        )
        is True
    )
    assert (
        is_predicted_refusal(
            "现有策划文档未明确说明该数值，暂未定案。已查阅章节：《SF_A02.md》[1]。",
            RefusalStage.NONE,
        )
        is True
    )
