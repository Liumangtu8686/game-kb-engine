"""离线评测实验室指标引擎与评测集 CRUD/校验/导出单测。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.config import ExpectedBehavior
from apps.workbench.eval_lab.dataset_service import DatasetLabService, JsonlDatasetRepository
from apps.workbench.eval_lab.interfaces import RetrievalEvalClient
from apps.workbench.eval_lab.metrics import (
    build_retrieval_report,
    evaluate_single_item,
    path_covers,
)
from apps.workbench.eval_lab.schemas import (
    DocIndexResponse,
    NamespaceInfo,
    RetrievalEvalEvidence,
    RetrievalEvalSearchHit,
    RetrievalEvalSearchResponse,
)
from engine.exceptions import EvalRunError
from engine.schemas import EvalDatasetItem


class _MockEvalClient(RetrievalEvalClient):
    def __init__(self, doc_index: DocIndexResponse | None = None) -> None:
        self._doc_index = doc_index or DocIndexResponse(
            index_namespace="prod",
            docs=["doc_a.md", "doc_b.md", "doc_c.md"],
            heading_paths_by_doc={
                "doc_a.md": ["战斗系统 > 伤害公式", "战斗系统 > 暴击率"],
                "doc_b.md": ["养成系统 > 强化规则"],
                "doc_c.md": ["商城系统 > 礼包"],
            },
        )

    async def get_namespaces(self) -> list[NamespaceInfo]:
        return [NamespaceInfo(index_namespace="prod", embedding_model="BAAI/bge-m3", revision=1)]

    async def get_doc_index(self, index_namespace: str = "prod") -> DocIndexResponse:
        return self._doc_index

    async def search_eval(
        self,
        query: str,
        index_namespace: str = "prod",
        config_override=None,
        top_k=None,
    ) -> RetrievalEvalSearchResponse:
        return RetrievalEvalSearchResponse()

    async def reload_admin(self) -> bool:
        return True


def _sample_item(
    item_id: str = "q1",
    exp_docs: list[str] | None = None,
    exp_paths: list[str] | None = None,
    is_unanswerable: bool = False,
) -> EvalDatasetItem:
    return EvalDatasetItem(
        id=item_id,
        question=f"问题 {item_id}",
        category="战斗系统",
        role="策划",
        expected_behavior=ExpectedBehavior.REFUSE if is_unanswerable else ExpectedBehavior.ANSWER,
        is_unanswerable=is_unanswerable,
        expected_docs=exp_docs if exp_docs is not None else ["doc_a.md"],
        expected_heading_paths=exp_paths if exp_paths is not None else ["战斗系统 > 伤害公式"],
        must_include_facts=["基础攻击力"],
    )


def test_path_covers_semantics() -> None:
    assert path_covers("战斗系统 > 伤害公式", "战斗系统 > 伤害公式")
    assert path_covers("战斗系统 > 伤害公式 > 暴击修正", "战斗系统 > 伤害公式")
    assert path_covers("战斗系统", "战斗系统 > 伤害公式")
    assert not path_covers("战斗系统 > 暴击率", "战斗系统 > 伤害公式")
    assert not path_covers("", "战斗系统")


def test_metrics_recall_mrr_multidoc_and_refusal_gap() -> None:
    item1 = _sample_item("q1", exp_docs=["doc_a.md", "doc_b.md"], exp_paths=["战斗系统 > 伤害公式", "养成系统 > 强化规则"])
    resp1 = RetrievalEvalSearchResponse(
        hits=[
            RetrievalEvalSearchHit(
                chunk_id="c1",
                doc_id="doc_x.md",
                heading_path="其他 > 杂项",
                score=0.50,
                text="无关",
                meta={"doc_id": "doc_x.md", "dense_sim": 0.4, "bm25_score": 0.2},
            ),
            RetrievalEvalSearchHit(
                chunk_id="c2",
                doc_id="doc_a.md",
                heading_path="战斗系统 > 伤害公式 > 物理",
                score=0.82,
                text="伤害公式说明",
                meta={"doc_id": "doc_a.md", "dense_sim": 0.82, "bm25_score": 3.5},
            ),
            RetrievalEvalSearchHit(
                chunk_id="c3",
                doc_id="doc_b.md",
                heading_path="养成系统 > 强化规则",
                score=0.71,
                text="强化规则说明",
                meta={"doc_id": "doc_b.md", "dense_sim": 0.71, "bm25_score": 2.1},
            ),
        ],
        expanded_heading_paths=["战斗系统 > 伤害公式", "养成系统 > 强化规则"],
        evidence=[RetrievalEvalEvidence(parent_id="p1", doc_id="doc_a.md", heading_path="战斗系统 > 伤害公式", char_len=200)],
        expand_mode="section",
    )
    row1 = evaluate_single_item(item1, resp1, k_list=[1, 3, 5], primary_k=5, latency_ms=12.0)
    assert row1["per_k"]["1"]["recall"] == 0.0
    assert row1["per_k"]["3"]["recall"] == 1.0
    assert row1["per_k"]["3"]["mrr"] == 0.5
    assert row1["per_k"]["3"]["all_docs_hit"] == 1.0
    assert row1["per_k"]["3"]["heading_recall"] == 1.0
    assert row1["expand_heading_recall"] == 1.0
    assert row1["is_badcase"] is False

    refuse_item = _sample_item("q2", exp_docs=[], exp_paths=[], is_unanswerable=True)
    refuse_resp = RetrievalEvalSearchResponse(
        hits=[RetrievalEvalSearchHit(chunk_id="c9", doc_id="doc_c.md", score=0.18, meta={"doc_id": "doc_c.md"})],
    )
    row2 = evaluate_single_item(refuse_item, refuse_resp, k_list=[1, 3, 5], primary_k=5, latency_ms=20.0)
    assert row2["has_expected_docs"] is False
    assert row2["is_badcase"] is False

    report = build_retrieval_report(
        run_id="ret_test01",
        eval_type="retrieval",
        tag="test",
        experiment_group="",
        index_namespace="prod",
        embedding_model="BAAI/bge-m3",
        revision=1,
        retrieval_params={"top_k": 5},
        results=[row1, row2],
        k_list=[1, 3, 5],
        primary_k=5,
        skipped_llm_only=0,
        latencies_ms=[12.0, 20.0],
    )
    assert report.summary.recall == 1.0
    assert report.summary.multi_doc_all_hit == 1.0
    assert report.summary.p50_latency_ms == 12.0
    assert report.summary.p95_latency_ms == 20.0
    assert report.score_separation.answerable_top1_mean == 0.5
    assert report.score_separation.refuse_top1_mean == 0.18
    assert report.score_separation.gap_mean == pytest.approx(0.32, abs=1e-4)


@pytest.mark.asyncio
async def test_dataset_crud_atomic_backup_validate_and_export(tmp_path: Path) -> None:
    ds_path = tmp_path / "eval_dataset.jsonl"
    bak_path = tmp_path / "eval_dataset.jsonl.bak"
    initial = _sample_item("q1")
    ds_path.write_text(json.dumps(initial.model_dump(mode="json"), ensure_ascii=False) + "\n", encoding="utf-8")

    repo = JsonlDatasetRepository(ds_path, bak_path)
    svc = DatasetLabService(repo, _MockEvalClient())

    listed = svc.list_items()
    assert listed.total == 1
    assert listed.categories == ["战斗系统"]

    created = svc.create_item(_sample_item("q2", exp_docs=["doc_b.md"], exp_paths=["养成系统 > 强化规则"]))
    assert created.id == "q2"
    assert bak_path.exists()

    with pytest.raises(EvalRunError):
        svc.create_item(_sample_item("q2"))

    updated = svc.update_item("q2", _sample_item("q2", exp_docs=["missing.md"], exp_paths=["战斗系统 > 伤害公"]))
    assert updated.expected_docs == ["missing.md"]

    validation = await svc.validate_dataset("prod")
    assert validation.valid is False
    assert any("missing.md" in err for err in validation.errors)
    assert any("建议改为" in err for err in validation.errors)
    assert "doc_c.md" in validation.uncovered_docs

    deleted = svc.delete_item("q2")
    assert deleted.deleted is True
    exported = svc.export_jsonl()
    assert '"id": "q1"' in exported
    assert '"id": "q2"' not in exported

    valid_after = await svc.validate_dataset("prod")
    assert valid_after.valid is True
