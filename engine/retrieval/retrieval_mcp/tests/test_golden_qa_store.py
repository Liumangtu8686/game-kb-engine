"""LocalGoldenQAStore 单元测试（空库安全、向量召回、哈希防过期与人工复核激活）。"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from engine.retrieval.retrieval_mcp.exceptions import GoldenQANotFoundError, StoreIOError
from engine.retrieval.retrieval_mcp.golden_qa_store import LocalGoldenQAStore
from engine.retrieval.retrieval_mcp.parent_store import LocalParentStore
from engine.retrieval.retrieval_mcp.schemas import BoundDocRef, GoldenQACreateRequest, GoldenQAPatchRequest, GoldenQAStatus
from engine.retrieval.retrieval_mcp.tests.conftest import FakeEmbedModel, make_sample_parents, write_parents_file


def test_empty_store_search_does_not_fail_or_load_embedder(tmp_path: Path, tmp_parents_path: Path) -> None:
    parent_store = LocalParentStore(parents_path=tmp_parents_path)
    loader_called = False

    def fail_if_called() -> FakeEmbedModel:
        nonlocal loader_called
        loader_called = True
        return FakeEmbedModel()

    qa_store = LocalGoldenQAStore(
        golden_qa_path=tmp_path / "data_store" / "golden_qa.jsonl",
        parent_store=parent_store,
        embed_model_loader=fail_if_called,
    )
    res = qa_store.search("体力恢复速度", top_k=2, min_score=0.85)
    assert res.hits == []
    assert loader_called is False


def test_create_search_and_auto_staleness(tmp_path: Path, tmp_parents_path: Path) -> None:
    parent_store = LocalParentStore(parents_path=tmp_parents_path)
    embed_model = FakeEmbedModel()
    qa_path = tmp_path / "data_store" / "golden_qa.jsonl"
    qa_store = LocalGoldenQAStore(golden_qa_path=qa_path, parent_store=parent_store, embed_model=embed_model)

    created = qa_store.create_record(
        GoldenQACreateRequest(
            question="自然体力上限和恢复间隔是多少？",
            verified_answer="自然恢复上限100点，每6分钟恢复1点。",
            reasoning_note="以星球开发系统 > 体力章节为准",
            bound_docs=[BoundDocRef(doc_id="planet_dev.md", doc_hash="")],
            source_badcase_id="bc_001",
        )
    )
    assert created.status == GoldenQAStatus.ACTIVE
    assert created.bound_docs[0].doc_hash == "hash_a_v1"
    assert qa_path.exists()

    hits = qa_store.search("自然体力上限和恢复间隔是多少？", top_k=2, min_score=0.95)
    assert len(hits.hits) == 1
    assert hits.hits[0].qa_id == created.qa_id
    assert hits.hits[0].similarity >= 0.99

    # 模拟源文档更新，content_hash 变更 -> 自动标为 stale 并退出召回
    mtime = os.path.getmtime(tmp_parents_path)
    write_parents_file(tmp_parents_path, make_sample_parents(hash_a="hash_a_v2"), bump_mtime=mtime + 5.0)
    assert qa_store.search("自然体力上限和恢复间隔是多少？", top_k=2, min_score=0.85).hits == []

    listed = qa_store.list_records(refresh_staleness=True)
    assert listed.stale_count == 1
    assert listed.active_count == 0
    assert "hash_a_v1 -> hash_a_v2" in listed.items[0].stale_reason


def test_persisted_stale_reactivate_via_patch(tmp_path: Path, tmp_parents_path: Path) -> None:
    parent_store = LocalParentStore(parents_path=tmp_parents_path)
    embed_model = FakeEmbedModel()
    qa_path = tmp_path / "data_store" / "golden_qa.jsonl"
    qa_store = LocalGoldenQAStore(golden_qa_path=qa_path, parent_store=parent_store, embed_model=embed_model)
    created = qa_store.create_record(
        GoldenQACreateRequest(
            question="自然体力上限和恢复间隔是多少？",
            verified_answer="旧口径",
            bound_docs=[BoundDocRef(doc_id="planet_dev.md", doc_hash="hash_a_old")],
        )
    )
    assert created.status == GoldenQAStatus.STALE

    reloaded_store = LocalGoldenQAStore(golden_qa_path=qa_path, parent_store=parent_store, embed_model=embed_model)
    assert reloaded_store.list_records().items[0].status == GoldenQAStatus.STALE

    patched = reloaded_store.patch_record(
        created.qa_id,
        GoldenQAPatchRequest(verified_answer="已核实：上限100点，每6分钟恢复1点。", refresh_doc_hashes=True),
    )
    assert patched.status == GoldenQAStatus.ACTIVE
    assert patched.stale_reason == ""
    assert patched.bound_docs[0].doc_hash == "hash_a_v1"

    hits = reloaded_store.search("自然体力上限和恢复间隔是多少？", top_k=2, min_score=0.95)
    assert len(hits.hits) == 1
    assert "已核实" in hits.hits[0].verified_answer


def test_missing_bound_doc_marks_stale_and_delete_works(tmp_path: Path, tmp_parents_path: Path) -> None:
    parent_store = LocalParentStore(parents_path=tmp_parents_path)
    qa_store = LocalGoldenQAStore(
        golden_qa_path=tmp_path / "data_store" / "golden_qa.jsonl",
        parent_store=parent_store,
        embed_model=FakeEmbedModel(),
    )
    rec = qa_store.create_record(
        GoldenQACreateRequest(
            question="已删除文档的问题",
            verified_answer="答案",
            bound_docs=[BoundDocRef(doc_id="removed_doc.md", doc_hash="old_hash")],
        )
    )
    assert rec.status == GoldenQAStatus.STALE
    assert "不存在或已移除" in rec.stale_reason

    with pytest.raises(GoldenQANotFoundError):
        qa_store.patch_record("gqa_missing", GoldenQAPatchRequest(verified_answer="x"))

    assert qa_store.delete_record(rec.qa_id) is True
    assert qa_store.delete_record(rec.qa_id) is False


def test_corrupt_jsonl_raises_store_io_error(tmp_path: Path, tmp_parents_path: Path) -> None:
    bad_path = tmp_path / "golden_qa.jsonl"
    bad_path.write_text("{invalid json\n", encoding="utf-8")
    parent_store = LocalParentStore(parents_path=tmp_parents_path)
    with pytest.raises(StoreIOError):
        LocalGoldenQAStore(
            golden_qa_path=bad_path,
            parent_store=parent_store,
            embed_model=FakeEmbedModel(),
        )
