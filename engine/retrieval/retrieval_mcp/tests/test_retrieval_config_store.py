"""全局可配置检索层存储与 Admin API 测试。"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from engine.retrieval.retrieval_mcp.config import RetrievalMCPSettings, StorageBackend
from engine.retrieval.retrieval_mcp.doc_service import DocService
from engine.retrieval.retrieval_mcp.retrieval_config_store import LocalRetrievalConfigStore
from engine.retrieval.retrieval_mcp.schemas import RetrievalConfigPayload
from engine.retrieval.retrieval_mcp.server import create_app


def test_retrieval_config_store_persists_and_applies_to_doc_service(tmp_path: Path) -> None:
    cfg_path = tmp_path / "retrieval_config.json"
    store = LocalRetrievalConfigStore(config_path=cfg_path)
    initial = store.get_config()
    assert initial.top_k == 5
    assert initial.min_score == 0.03
    assert cfg_path.exists()

    updated = store.update_config(
        initial.model_copy(update={"top_k": 8, "min_score": 0.12, "rrf_k": 40, "refusal_top1_threshold": 0.42})
    )
    assert updated.top_k == 8

    captured: list[tuple] = []

    class _FakeRetriever:
        def retrieve_structured(self, query, cfg, refusal_threshold=0.3):
            captured.append((query, cfg, refusal_threshold))
            return {
                "query": query,
                "expand_mode": cfg.expand,
                "top1_score": 0.88,
                "low_confidence": False,
                "refusal_threshold_hint": refusal_threshold,
                "retrieval_ms": 5,
                "chunks": [],
            }

    class _FakeParents:
        def get_all_parents(self):
            return {}

        def get_doc_hash(self, doc_id):
            return None

        def reload(self):
            pass

    svc = DocService(parent_store=_FakeParents(), retriever=_FakeRetriever(), retrieval_config_store=store)
    import asyncio
    asyncio.run(svc.search_game_docs("测试问题"))
    assert len(captured) == 1
    _, used_cfg, used_threshold = captured[0]
    assert used_cfg.top_k == 8
    assert used_cfg.min_score == 0.12
    assert used_cfg.rrf_k == 40
    assert used_threshold == 0.42


def test_admin_retrieval_config_endpoints(tmp_path: Path, tmp_parents_path: Path) -> None:
    from engine.retrieval.retrieval_mcp.golden_qa_store import LocalGoldenQAStore
    from engine.retrieval.retrieval_mcp.parent_store import LocalParentStore
    from engine.retrieval.retrieval_mcp.tests.conftest import FakeEmbedModel, FakeRetriever

    settings = RetrievalMCPSettings().model_copy(
        update={
            "storage_backend": StorageBackend.LOCAL,
            "parents_path": tmp_parents_path,
            "golden_qa_path": tmp_path / "golden.jsonl",
            "retrieval_config_path": tmp_path / "retrieval_config.json",
        }
    )
    embed_model = FakeEmbedModel()
    retriever = FakeRetriever(embed_model=embed_model)
    parent_store = LocalParentStore(parents_path=tmp_parents_path, registry=retriever.registry)
    qa_store = LocalGoldenQAStore(
        golden_qa_path=settings.golden_qa_path,
        parent_store=parent_store,
        embed_model=embed_model,
    )
    app = create_app(
        settings=settings,
        parent_store=parent_store,
        golden_qa_store=qa_store,
        retriever=retriever,
    )
    with TestClient(app) as client:
        r1 = client.get("/admin/retrieval-config")
        assert r1.status_code == 200
        body = r1.json()
        body["top_k"] = 7
        body["min_score"] = 0.09
        r2 = client.put("/admin/retrieval-config", json=body)
        assert r2.status_code == 200
        assert r2.json()["top_k"] == 7
        assert r2.json()["min_score"] == 0.09

        r3 = client.post("/admin/retrieval-config/reset")
        assert r3.status_code == 200
        assert r3.json()["top_k"] == 5
        assert r3.json()["min_score"] == 0.03
