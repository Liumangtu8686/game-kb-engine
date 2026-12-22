"""DocService 单元测试（混合检索封装、文档列表、多级目录与章节读取）。"""
from __future__ import annotations

from pathlib import Path

import pytest

from engine.retrieval.retrieval_mcp.config import MAX_SEARCH_TOP_K, RetrievalMCPSettings
from engine.retrieval.retrieval_mcp.doc_service import DocService
from engine.retrieval.retrieval_mcp.exceptions import DocumentNotFoundError, SectionNotFoundError
from engine.retrieval.retrieval_mcp.parent_store import LocalParentStore
from engine.retrieval.retrieval_mcp.tests.conftest import FakeRetriever


@pytest.mark.asyncio
async def test_search_game_docs_uses_production_config_and_clamps_top_k(
    tmp_parents_path: Path,
    test_settings: RetrievalMCPSettings,
) -> None:
    store = LocalParentStore(parents_path=tmp_parents_path)
    retriever = FakeRetriever()
    service = DocService(parent_store=store, retriever=retriever, settings=test_settings)

    resp = await service.search_game_docs("体力恢复间隔", top_k=99)
    assert resp.top1_score == pytest.approx(0.88)
    assert len(resp.chunks) == 1
    assert resp.chunks[0].doc_id == "planet_dev.md"
    assert retriever.calls[0]["cfg"].top_k == MAX_SEARCH_TOP_K
    assert retriever.calls[0]["cfg"].enable_bm25 is True
    assert retriever.calls[0]["cfg"].enable_rerank is True
    assert retriever.calls[0]["refusal_threshold"] == test_settings.refusal_top1_threshold


@pytest.mark.asyncio
async def test_list_game_docs_filters_by_keyword(
    tmp_parents_path: Path,
    test_settings: RetrievalMCPSettings,
) -> None:
    store = LocalParentStore(parents_path=tmp_parents_path)
    service = DocService(parent_store=store, retriever=FakeRetriever(), settings=test_settings)

    all_docs = await service.list_game_docs()
    assert all_docs.total == 2
    assert [d.doc_id for d in all_docs.docs] == ["arena_rules.md", "planet_dev.md"]
    planet = next(d for d in all_docs.docs if d.doc_id == "planet_dev.md")
    assert planet.section_count == 3
    assert planet.doc_hash == "hash_a_v1"

    filtered = await service.list_game_docs(keyword="ARENA")
    assert filtered.total == 1
    assert filtered.docs[0].doc_id == "arena_rules.md"


@pytest.mark.asyncio
async def test_get_doc_outline_and_missing_doc(
    tmp_parents_path: Path,
    test_settings: RetrievalMCPSettings,
) -> None:
    store = LocalParentStore(parents_path=tmp_parents_path)
    service = DocService(parent_store=store, retriever=FakeRetriever(), settings=test_settings)

    outline = await service.get_doc_outline("planet_dev.md")
    assert outline.doc_hash == "hash_a_v1"
    assert [n.level for n in outline.nodes] == [0, 2, 2, 3]
    assert outline.nodes[-1].heading_path == "星球开发系统 > 资源点 > 建设"

    with pytest.raises(DocumentNotFoundError):
        await service.get_doc_outline("unknown.md")


@pytest.mark.asyncio
async def test_read_doc_section_exact_suffix_full_and_errors(
    tmp_parents_path: Path,
    test_settings: RetrievalMCPSettings,
) -> None:
    store = LocalParentStore(parents_path=tmp_parents_path)
    service = DocService(parent_store=store, retriever=FakeRetriever(), settings=test_settings)

    exact = await service.read_doc_section("planet_dev.md", heading_path="星球开发系统 > 体力")
    assert exact.full_doc is False
    assert "每6分钟恢复1点" in exact.text

    suffix = await service.read_doc_section("planet_dev.md", heading_path="建设")
    assert suffix.parent_id == "planet_dev.md#C2S1"

    full = await service.read_doc_section("planet_dev.md", full_doc=True)
    assert full.full_doc is True
    assert full.parent_id == "planet_dev.md#DOC"

    with pytest.raises(SectionNotFoundError):
        await service.read_doc_section("planet_dev.md", heading_path="不存在章节")

    with pytest.raises(DocumentNotFoundError):
        await service.read_doc_section("missing.md", full_doc=True)


def test_load_project_dotenv_respects_existing_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from engine.retrieval.retrieval_mcp.config import load_project_dotenv

    env_file = tmp_path / ".env"
    env_file.write_text("SILICONFLOW_API_KEY=sk-from-dotenv\nRERANK_API_KEY=sk-rerank-dotenv\n", encoding="utf-8")
    monkeypatch.setenv("SILICONFLOW_API_KEY", "sk-explicit-env")
    monkeypatch.delenv("RERANK_API_KEY", raising=False)

    assert load_project_dotenv(env_file) is True
    import os

    assert os.environ["SILICONFLOW_API_KEY"] == "sk-explicit-env"
    assert os.environ["RERANK_API_KEY"] == "sk-rerank-dotenv"
