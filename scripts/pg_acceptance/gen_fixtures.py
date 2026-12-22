"""生成 PG 迁移验收用的本地测试数据。

特点：
- 时间戳、ID 全部固定，重复生成的结果完全一致。
- 黄金错题的绑定文档优先读取 demo_starfield 演示文档（或 parents.json）及其内容哈希，另含一条故意过期的记录。
- 输出只写入 scripts/pg_acceptance/fixtures/，不触碰运行态数据目录。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
from pathlib import Path
import shutil
import sys
from typing import Any

from _common import BASE_DIR, FIXTURES_DIR, setup_logging

setup_logging()
logger = logging.getLogger("acceptance")

BASE_TS = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)


def _ts(offset_minutes: int) -> str:
    """生成固定基准时间加偏移的 ISO 时间串。"""
    return (BASE_TS + timedelta(minutes=offset_minutes)).isoformat()


_DEFAULT_DEMO_DOCS: tuple[tuple[str, str], ...] = (
    ("a/SF_A01.md", "demo_starfield_sf_a01_v1"),
    ("a/SF_A02.md", "demo_starfield_sf_a02_v1"),
    ("a/SF_A03.md", "demo_starfield_sf_a03_v1"),
    ("a/SF_A04.md", "demo_starfield_sf_a04_v1"),
)


def _load_demo_docs() -> list[tuple[str, str]]:
    """加载演示文档 ID 与内容指纹（优先读 parents.json，否则回退 demo_starfield 夹具）。"""
    parents_path = BASE_DIR / "parents.json"
    if parents_path.is_file():
        parents = json.loads(parents_path.read_text(encoding="utf-8"))
        docs = sorted(
            (str(node["doc_id"]), str(node.get("content_hash") or ""))
            for key, node in parents.items()
            if key.endswith("#DOC") and node.get("doc_id")
        )
        if len(docs) >= 4:
            return docs
    demo_root = BASE_DIR / "packs" / "demo_starfield" / "knowledge"
    resolved: list[tuple[str, str]] = []
    for rel_path, seed in _DEFAULT_DEMO_DOCS:
        doc_file = demo_root / rel_path
        raw = doc_file.read_bytes() if doc_file.is_file() else seed.encode("utf-8")
        resolved.append((rel_path, hashlib.sha256(raw).hexdigest()))
    return resolved


def _golden_qa_records(docs: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """5 条黄金错题：生效、多文档绑定、已过期、已归档、无绑定且版本号大于 1。"""
    return [
        {
            "qa_id": "gqa_accpt_001",
            "question": "验收样例：公会等级上限是多少？",
            "verified_answer": "公会等级上限为 30 级，见公会系统设计文档。",
            "reasoning_note": "来自 Badcase 回流，人工核对过",
            "source_doc_id": docs[0][0],
            "bound_docs": [{"doc_id": docs[0][0], "doc_hash": docs[0][1]}],
            "is_stale": False,
            "status": "active",
            "stale_reason": "",
            "source_badcase_id": "bc_accpt_002",
            "version": 1,
            "created_at": _ts(0),
            "updated_at": _ts(5),
        },
        {
            "qa_id": "gqa_accpt_002",
            "question": "验收样例：跨文档口径冲突时以哪份文档为准？",
            "verified_answer": "以数值配置表为准，并在回答中指出两份文档的冲突。",
            "reasoning_note": "",
            "source_doc_id": docs[1][0],
            "bound_docs": [
                {"doc_id": docs[1][0], "doc_hash": docs[1][1]},
                {"doc_id": docs[2][0], "doc_hash": docs[2][1]},
            ],
            "is_stale": False,
            "status": "active",
            "stale_reason": "",
            "source_badcase_id": "",
            "version": 2,
            "created_at": _ts(10),
            "updated_at": _ts(30),
        },
        {
            "qa_id": "gqa_accpt_003",
            "question": "验收样例：限时活动的刷新时间？",
            "verified_answer": "每日 05:00 刷新。",
            "reasoning_note": "绑定文档已改版，等待复核",
            "source_doc_id": docs[3][0],
            "bound_docs": [{"doc_id": docs[3][0], "doc_hash": "stale_hash_on_purpose"}],
            "is_stale": True,
            "status": "stale",
            "stale_reason": f"绑定文档已更新: {docs[3][0]} (stale_hash_on_purpose -> {docs[3][1]})",
            "source_badcase_id": "",
            "version": 4,
            "created_at": _ts(20),
            "updated_at": _ts(40),
        },
        {
            "qa_id": "gqa_accpt_004",
            "question": "验收样例：已下线的旧抽奖概率？",
            "verified_answer": "该玩法已下线，不再提供概率数据。",
            "reasoning_note": "",
            "source_doc_id": "",
            "bound_docs": [],
            "is_stale": False,
            "status": "archived",
            "stale_reason": "",
            "source_badcase_id": "",
            "version": 1,
            "created_at": _ts(25),
            "updated_at": _ts(45),
        },
        {
            "qa_id": "gqa_accpt_005",
            "question": "验收样例：VIP 经验加成规则？",
            "verified_answer": "VIP 每级增加 5% 经验加成，可与其他加成叠加。",
            "reasoning_note": "第三次人工修订",
            "source_doc_id": "",
            "bound_docs": [],
            "is_stale": False,
            "status": "active",
            "stale_reason": "",
            "source_badcase_id": "",
            "version": 3,
            "created_at": _ts(35),
            "updated_at": _ts(60),
        },
    ]


def _badcase_records(docs: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """7 条 Badcase：覆盖待审核（多种归因）、已沉淀评测集、已入错题本、文档问题、已忽略。"""
    from engine.config import BadcaseReason, BadcaseStatus, ChatMode, RefusalStage
    from engine.schemas import BadcaseRecord, ChatTrace, RetrievedChunkRef

    specs = [
        ("bc_accpt_001", BadcaseStatus.PENDING, BadcaseReason.HALLUCINATION, "编造了不存在的数值", ChatMode.FAST, RefusalStage.NONE, 0.41, True),
        ("bc_accpt_002", BadcaseStatus.PENDING, BadcaseReason.RETRIEVAL_MISS, "没检索到相关章节", ChatMode.FAST, RefusalStage.RETRIEVAL, 0.12, False),
        ("bc_accpt_003", BadcaseStatus.GRADUATED_EVAL, BadcaseReason.CONFLICT_MISSED, "", ChatMode.DEEP, RefusalStage.NONE, 0.66, True),
        ("bc_accpt_004", BadcaseStatus.GRADUATED_GOLDEN_QA, BadcaseReason.SHOULD_REFUSE, "", ChatMode.FAST, RefusalStage.NONE, 0.55, True),
        ("bc_accpt_005", BadcaseStatus.DOC_ISSUE_LOGGED, BadcaseReason.INCOMPLETE, "文档本身缺少数值", ChatMode.FAST, RefusalStage.NONE, 0.73, True),
        ("bc_accpt_006", BadcaseStatus.IGNORED, BadcaseReason.OVER_REFUSAL, "用户误点", ChatMode.FAST, RefusalStage.GENERATION, 0.38, False),
        ("bc_accpt_007", BadcaseStatus.PENDING, BadcaseReason.BAD_CITATION, "", ChatMode.DEEP, RefusalStage.NONE, 0.52, True),
    ]
    records: list[dict[str, Any]] = []
    for idx, (bc_id, status, reason, note, mode, refusal, top1, with_chunks) in enumerate(specs):
        trace = ChatTrace(
            request_id=f"req_accpt_{idx + 1:03d}",
            mode=mode,
            original_query=f"验收样例问题 {idx + 1}：某系统的具体规则是什么？",
            rewritten_query=f"验收样例问题 {idx + 1}（含历史改写）",
            top1_score=top1,
            refusal_stage=refusal,
            retrieval_ms=80 + idx * 7,
            ttft_ms=300 + idx * 15,
            total_ms=1200 + idx * 90,
            chunks=[
                RetrievedChunkRef(
                    index=1,
                    doc_id=docs[idx % 4][0],
                    doc_hash=docs[idx % 4][1],
                    heading_path="验收/样例章节",
                    score=top1,
                    expanded_text="验收样例片段原文。",
                )
            ] if with_chunks else [],
            model_config_safe={"provider": "deepseek", "model": "deepseek-chat", "api_key": ""},
        )
        record = BadcaseRecord(
            badcase_id=bc_id,
            status=status,
            reason=reason,
            note=note,
            answer="验收样例回答 [1]" if with_chunks else "检索置信度不足，无法回答。",
            trace=trace,
            graduated_eval_id="eval_accpt_from_bc_003" if status == BadcaseStatus.GRADUATED_EVAL else "",
            graduated_golden_qa_id="gqa_accpt_001" if status == BadcaseStatus.GRADUATED_GOLDEN_QA else "",
            created_at=datetime.fromisoformat(_ts(100 + idx * 10)),
            updated_at=datetime.fromisoformat(_ts(100 + idx * 10 + 1)),
        )
        records.append(json.loads(record.model_dump_json()))
    return records


def _eval_reports() -> list[dict[str, Any]]:
    """3 份评测报告：Fast 完成（带 Judge）、Deep 失败、Fast 完成单题。"""
    from engine.config import ChatMode, ExpectedBehavior, RefusalStage
    from engine.schemas import EvalItemResult, EvalReport, EvalSummaryMetrics, LLMUsage, RetrievedChunkRef

    def item(seq: int, behavior: ExpectedBehavior, refused: bool, error: str = "") -> EvalItemResult:
        return EvalItemResult(
            id=f"eval_item_{seq:03d}",
            category="cross_doc_conflict" if seq % 2 else "tbd_and_unanswerable",
            difficulty="medium",
            question=f"验收评测题 {seq}",
            expected_behavior=behavior,
            answer="" if refused else f"验收评测回答 {seq} [1]",
            refusal_stage=RefusalStage.RETRIEVAL if refused else RefusalStage.NONE,
            predicted_refused=refused,
            refusal_correct=True,
            has_citations=not refused,
            top1_score=0.5 if refused else 0.8,
            retrieval_ms=90 + seq,
            ttft_ms=250 + seq,
            total_ms=900 + seq * 10,
            usage=LLMUsage(prompt_tokens=100 + seq, completion_tokens=20 + seq, total_tokens=120 + 2 * seq),
            judge_faithfulness=None if refused else 0.9,
            judge_coverage=None if refused else 0.85,
            chunks=[] if refused else [RetrievedChunkRef(index=1, doc_id="fixture_doc.md", score=0.8)],
            error=error,
        )

    completed_items = [
        item(1, ExpectedBehavior.ANSWER, False),
        item(2, ExpectedBehavior.REFUSE, True),
        item(3, ExpectedBehavior.POINT_OUT_CONFLICT, False),
    ]
    summary = EvalSummaryMetrics(
        total_items=3,
        completed_items=3,
        error_count=0,
        hard_refusal_accuracy=1.0,
        overall_refusal_accuracy=1.0,
        citation_compliance_rate=1.0,
        avg_faithfulness=0.9,
        avg_coverage=0.85,
        avg_retrieval_ms=92.0,
        avg_ttft_ms=252.0,
        avg_total_ms=920.0,
        total_prompt_tokens=306,
        total_completion_tokens=66,
    )
    failed_summary = EvalSummaryMetrics(total_items=2, completed_items=1, error_count=1)
    single_summary = EvalSummaryMetrics(total_items=1, completed_items=1)
    reports = [
        EvalReport(
            run_id="e2e_accpt_0001_fast_completed",
            status="completed",
            created_at=datetime.fromisoformat(_ts(200)),
            updated_at=datetime.fromisoformat(_ts(260)),
            mode=ChatMode.FAST,
            llm_config_safe={"provider": "deepseek", "model": "deepseek-chat"},
            judge_config_safe={"provider": "openai", "model": "gpt-4o-mini"},
            summary=summary,
            items=completed_items,
        ),
        EvalReport(
            run_id="e2e_accpt_0002_deep_failed",
            status="failed",
            created_at=datetime.fromisoformat(_ts(300)),
            updated_at=datetime.fromisoformat(_ts(330)),
            mode=ChatMode.DEEP,
            llm_config_safe={"provider": "gemini", "model": "gemini-2.5-flash"},
            summary=failed_summary,
            items=[item(4, ExpectedBehavior.ANSWER, False), item(5, ExpectedBehavior.STATE_TBD_OR_RESERVED, False, error="LLM 请求超时")],
        ),
        EvalReport(
            run_id="e2e_accpt_0003_fast_single",
            status="completed",
            created_at=datetime.fromisoformat(_ts(400)),
            updated_at=datetime.fromisoformat(_ts(410)),
            mode=ChatMode.FAST,
            llm_config_safe={"provider": "openai", "model": "gpt-4o-mini"},
            summary=single_summary,
            items=[item(6, ExpectedBehavior.ANSWER, False)],
        ),
    ]
    return [json.loads(rep.model_dump_json()) for rep in reports]


def _write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")


def generate() -> dict[str, Any]:
    """生成全部测试数据并返回清单。"""
    if FIXTURES_DIR.exists():
        shutil.rmtree(FIXTURES_DIR)
    docs = _load_demo_docs()

    golden = _golden_qa_records(docs)
    _write_jsonl(FIXTURES_DIR / "data_store" / "golden_qa.jsonl", golden)
    _write_jsonl(FIXTURES_DIR / "data_store" / "badcases.jsonl", _badcase_records(docs))

    real_config = BASE_DIR / "data_store" / "retrieval_config.json"
    config_dir = FIXTURES_DIR / "data_store"
    config_dir.mkdir(parents=True, exist_ok=True)
    if real_config.is_file():
        shutil.copyfile(real_config, config_dir / "retrieval_config.json")
    else:
        (config_dir / "retrieval_config.json").write_text('{"top_k": 6}\n', encoding="utf-8")

    reports = _eval_reports()
    for rep in reports:
        path = FIXTURES_DIR / "llm_app" / "eval_e2e_runs" / f"{rep['run_id']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")

    manifest = {
        "golden_qa": len(golden),
        "badcases": 7,
        "eval_reports": len(reports),
        "retrieval_config": 1,
        "bound_demo_docs": [doc_id for doc_id, _ in docs[:4]],
        "generated_at_fixed_base": BASE_TS.isoformat(),
    }
    (FIXTURES_DIR / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    summary = generate()
    logger.info("测试数据已生成到 %s", FIXTURES_DIR)
    logger.info("黄金错题 %d 条 | Badcase %d 条 | 评测报告 %d 份 | 检索配置 1 份", summary["golden_qa"], summary["badcases"], summary["eval_reports"])
    sys.exit(0)
