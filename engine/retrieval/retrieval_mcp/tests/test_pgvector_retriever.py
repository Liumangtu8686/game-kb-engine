"""pgvector 混合检索、kb_state.revision 双缓冲重载、父块回源及 /internal/embed 单元测试。"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
from typing import Any, Iterator

from fastapi.testclient import TestClient
import pytest

from engine.retrieval.rag_core.config import RetrievalConfig
from engine.retrieval.retrieval_mcp.config import (
    EMBED_MAX_TEXTS_PER_BATCH,
    RetrievalMCPSettings,
    StorageBackend,
    VectorBackend,
)
from engine.retrieval.retrieval_mcp.doc_service import DocService
from engine.retrieval.retrieval_mcp.exceptions import EmbeddingModelMismatchError, IndexNamespaceNotFoundError
from engine.retrieval.retrieval_mcp.golden_qa_store import LocalGoldenQAStore
from engine.retrieval.retrieval_mcp.pg_parent_store import PostgresParentStore
from engine.retrieval.retrieval_mcp.pg_retrieval_config_store import PostgresRetrievalConfigStore
from engine.retrieval.retrieval_mcp.pg_vector_retriever import PgVectorDenseRetriever, PgVectorHybridRetriever
from engine.retrieval.retrieval_mcp.server import create_app
from engine.retrieval.retrieval_mcp.tests.conftest import FakeEmbedModel


class _FakeReadOnlyCursor:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakeReadOnlyCursor:
        return self

    def __exit__(self, *_args: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
        assert sql.lstrip().upper().startswith("SELECT")
        self._rows = self._handler(sql, params)

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


class _FakeReadOnlyConn:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    def cursor(self) -> _FakeReadOnlyCursor:
        return _FakeReadOnlyCursor(self._handler)


class _FakeReadOnlyPool:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    @contextmanager
    def connection(self) -> Iterator[_FakeReadOnlyConn]:
        yield _FakeReadOnlyConn(self._handler)


def _sample_pg_state() -> dict[str, Any]:
    return {
        "revision": 1,
        "embedding_model": "BAAI/bge-m3",
        "parents": [
            ("doc_a.md#DOC", "doc_a.md", 0, "月卡系统", "# 月卡系统\n每日领取100钻", 20, "hash_doc_a", {}),
            ("doc_a.md#P1", "doc_a.md", 2, "月卡系统 > 权益", "## 权益\n购买后每日返还100钻石。", 20, "hash_p1", {}),
            ("doc_c.md#DOC", "doc_c.md", 0, "体力系统", "# 体力系统\n自然恢复说明", 16, "hash_doc_c", {}),
            ("doc_c.md#P1", "doc_c.md", 2, "体力系统 > 上限", "## 上限\n自然体力上限100点。", 16, "hash_cp1", {}),
        ],
        "children": [
            {
                "chunk_id": "doc_a.md#0",
                "namespace": "prod",
                "doc_id": "doc_a.md",
                "parent_id": "doc_a.md#P1",
                "chunk_index": 0,
                "heading_path": "月卡系统 > 权益",
                "content": "购买后每日返还100钻石。",
                "search_text": "月卡系统 > 权益 购买后每日返还100钻石。",
                "content_hash": "ch_0",
                "dense_sim": 0.91,
                "metadata": {
                    "linked_db_tables": ["sx_cm_sub"],
                    "doc_metadata": {"system_module": "monetization", "version": "1.2"},
                    "chapter_id": "doc_a.md#P1",
                    "section_ids": "doc_a.md#P1",
                    "images": "images/card.png",
                },
            },
            {
                "chunk_id": "doc_c.md#0",
                "namespace": "prod",
                "doc_id": "doc_c.md",
                "parent_id": "doc_c.md#P1",
                "chunk_index": 0,
                "heading_path": "体力系统 > 上限",
                "content": "自然体力上限100点。",
                "search_text": "体力系统 > 上限 自然体力上限100点。",
                "content_hash": "ch_c0",
                "dense_sim": 0.42,
                "metadata": {"chapter_id": "doc_c.md#P1"},
            },
            {
                "chunk_id": "doc_c.md#1",
                "namespace": "prod",
                "doc_id": "doc_c.md",
                "parent_id": "doc_c.md#P1",
                "chunk_index": 1,
                "heading_path": "体力系统 > 恢复",
                "content": "每6分钟恢复1点体力。",
                "search_text": "体力系统 > 恢复 每6分钟恢复1点体力。",
                "content_hash": "ch_c1",
                "dense_sim": 0.35,
                "metadata": {"chapter_id": "doc_c.md#P1"},
            },
        ],
    }


def _make_pg_handler(state: dict[str, Any], query_log: list[str] | None = None):
    def handler(sql: str, params: tuple[Any, ...] | None = None) -> list[tuple[Any, ...]]:
        if query_log is not None:
            query_log.append(sql)
        if "SELECT embedding_model" in sql and "FROM kb_state" in sql:
            ns = params[0] if params else "prod"
            return [(state["embedding_model"],)] if ns in state.get("namespaces", {"prod"}) else []
        if "SELECT revision" in sql and "FROM kb_state" in sql:
            ns = params[0] if params else "prod"
            return [(state["revision"],)] if ns in state.get("namespaces", {"prod"}) else []
        if "WHERE parent_id = %s" in sql:
            target = params[0] if params else ""
            return [row for row in state["parents"] if row[0] == target]
        if "FROM parent_chunks" in sql:
            return list(state["parents"])
        if "1.0 - (embedding <=>" in sql:
            ns = params[1] if params and len(params) > 1 else "prod"
            limit = int(params[3]) if params and len(params) > 3 else 10
            matched = [c for c in state["children"] if c["namespace"] == ns]
            return [
                (
                    c["chunk_id"], c["doc_id"], c["parent_id"], c["chunk_index"],
                    c["heading_path"], c["content"], c["content_hash"], c["metadata"], c["dense_sim"],
                )
                for c in matched[:limit]
            ]
        if "search_text" in sql and "FROM child_chunks" in sql:
            ns = params[0] if params else "prod"
            return [
                (
                    c["chunk_id"], c["doc_id"], c["parent_id"], c["chunk_index"],
                    c["heading_path"], c["content"], c["search_text"], c["content_hash"], c["metadata"],
                )
                for c in state["children"]
                if c["namespace"] == ns
            ]
        return []

    return handler


class _TransientParentStore:
    def __init__(self) -> None:
        self.miss_calls: list[str] = []

    def get_all_parents(self) -> dict[str, dict[str, Any]]:
        return {
            "doc_a.md#DOC": {
                "parent_id": "doc_a.md#DOC",
                "doc_id": "doc_a.md",
                "level": 0,
                "heading_path": "月卡系统",
                "text": "# 月卡系统",
                "char_len": 6,
                "content_hash": "hash_doc_a",
            }
        }

    def get_parent_by_id(self, parent_id: str) -> dict[str, Any] | None:
        self.miss_calls.append(parent_id)
        if parent_id == "doc_a.md#TRANSIENT":
            return {
                "parent_id": "doc_a.md#TRANSIENT",
                "doc_id": "doc_a.md",
                "level": 2,
                "heading_path": "月卡系统 > 瞬态父块",
                "text": "## 瞬态父块\n回源补齐的父块全文",
                "char_len": 20,
                "content_hash": "hash_tr",
            }
        return None

    def get_doc_hash(self, _doc_id: str) -> str | None:
        return "hash_doc_a"

    def reload(self) -> None:
        return None


def _build_pg_test_app(tmp_path: Path, state: dict[str, Any], admin_token: str = ""):
    pool = _FakeReadOnlyPool(_make_pg_handler(state))
    parent_store = PostgresParentStore(pg_pool=pool)
    fake_embed = FakeEmbedModel()
    retriever = PgVectorHybridRetriever(pg_pool=pool, parent_store=parent_store, embed_model=fake_embed)
    retriever.registry._embed_models["BAAI/bge-m3"] = fake_embed
    settings = RetrievalMCPSettings(_env_file=None).model_copy(
        update={
            "storage_backend": StorageBackend.POSTGRES,
            "vector_backend": VectorBackend.PGVECTOR,
            "golden_qa_path": tmp_path / "golden_qa.jsonl",
            "admin_token": admin_token,
        }
    )
    qa_store = LocalGoldenQAStore(
        golden_qa_path=settings.golden_qa_path,
        parent_store=parent_store,
        embed_model=fake_embed,
    )
    rc_store = PostgresRetrievalConfigStore(pg_pool=pool)
    doc_service = DocService(parent_store=parent_store, retriever=retriever, settings=settings)
    return create_app(
        settings=settings,
        parent_store=parent_store,
        golden_qa_store=qa_store,
        doc_service=doc_service,
        retriever=retriever,
        retrieval_config_store=rc_store,
    )


def test_windows_cpu_guard_and_vector_backend_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    import engine.retrieval.retrieval_mcp.server  # noqa: F401

    assert os.environ.get("OMP_NUM_THREADS") == "1"
    assert os.environ.get("MKL_NUM_THREADS") == "1"
    assert os.environ.get("OPENBLAS_NUM_THREADS") == "1"
    assert os.environ.get("TOKENIZERS_PARALLELISM") == "false"
    assert os.environ.get("KMP_DUPLICATE_LIB_OK") == "TRUE"

    monkeypatch.delenv("VECTOR_BACKEND", raising=False)
    monkeypatch.delenv("STORAGE_BACKEND", raising=False)
    local_cfg = RetrievalMCPSettings(_env_file=None)
    assert local_cfg.vector_backend == VectorBackend.CHROMA

    pg_cfg = RetrievalMCPSettings(_env_file=None, STORAGE_BACKEND=StorageBackend.POSTGRES.value)
    assert pg_cfg.vector_backend == VectorBackend.PGVECTOR

    override_cfg = RetrievalMCPSettings(
        _env_file=None,
        STORAGE_BACKEND=StorageBackend.POSTGRES.value,
        VECTOR_BACKEND=VectorBackend.CHROMA.value,
    )
    assert override_cfg.vector_backend == VectorBackend.CHROMA


def test_pgvector_dense_retriever_scoring_metadata_and_model_mismatch() -> None:
    state = _sample_pg_state()
    pool = _FakeReadOnlyPool(_make_pg_handler(state))
    dense = PgVectorDenseRetriever(pg_pool=pool, embed_model=FakeEmbedModel())

    cfg = RetrievalConfig.production_default()
    hits = dense.dense_search("每日返还多少钻石？", cfg, final_k=5, index_namespace="prod")
    assert hits[0]["id"] == "doc_a.md#0"
    assert hits[0]["dense_sim"] == pytest.approx(0.91)
    assert hits[0]["meta"]["linked_db_tables"] == ["sx_cm_sub"]
    assert hits[0]["meta"]["doc_metadata"] == {"system_module": "monetization", "version": "1.2"}
    assert hits[0]["meta"]["doc_parent_id"] == "doc_a.md#DOC"
    assert hits[0]["meta"]["chapter_id"] == "doc_a.md#P1"
    assert hits[0]["meta"]["images"] == "images/card.png"

    wrong_cfg = RetrievalConfig.from_dict({"embedding_model": "BAAI/bge-small-zh-v1.5"})
    with pytest.raises(EmbeddingModelMismatchError):
        dense.dense_search("test", wrong_cfg, final_k=5, index_namespace="prod")

    with pytest.raises(IndexNamespaceNotFoundError):
        dense.dense_search("test", cfg, final_k=5, index_namespace="unknown_ns")


def test_pg_parent_store_get_parent_by_id_cache_and_fallback() -> None:
    state = _sample_pg_state()
    queries: list[str] = []
    pool = _FakeReadOnlyPool(_make_pg_handler(state, query_log=queries))
    store = PostgresParentStore(pg_pool=pool)

    cached = store.get_parent_by_id("doc_a.md#P1")
    assert cached is not None
    assert cached["heading_path"] == "月卡系统 > 权益"
    assert len(queries) == 1

    state["parents"].append(
        ("doc_a.md#P2", "doc_a.md", 2, "月卡系统 > 续费", "## 续费\n最多叠加180天。", 16, "hash_p2", {})
    )
    fetched = store.get_parent_by_id("doc_a.md#P2")
    assert fetched is not None
    assert "最多叠加180天" in fetched["text"]
    assert sum(1 for q in queries if "WHERE parent_id = %s" in q) == 1

    cached_again = store.get_parent_by_id("doc_a.md#P2")
    assert cached_again is not None
    assert sum(1 for q in queries if "WHERE parent_id = %s" in q) == 1
    assert store.get_parent_by_id("doc_a.md#MISSING") is None


def test_hybrid_retriever_double_buffered_reload_and_alias_bm25() -> None:
    state = _sample_pg_state()
    pool = _FakeReadOnlyPool(_make_pg_handler(state))
    parent_store = PostgresParentStore(pg_pool=pool)
    retriever = PgVectorHybridRetriever(pg_pool=pool, parent_store=parent_store, embed_model=FakeEmbedModel())

    cfg = RetrievalConfig.production_default()
    cfg.enable_rerank = False
    cfg.min_score = 0.0

    first = retriever.retrieve_structured("月卡每天给多少钻", cfg, refusal_threshold=0.01)
    assert retriever.loaded_revision == 1
    assert retriever.chunk_count == 3
    assert first["chunks"][0]["doc_id"] == "doc_a.md"
    assert first["chunks"][0]["doc_hash"] == "hash_doc_a"

    state["revision"] = 2
    state["parents"].extend(
        [
            ("doc_b.md#DOC", "doc_b.md", 0, "战令系统", "# 战令系统\n赛季通行证说明", 18, "hash_doc_b", {}),
            ("doc_b.md#P1", "doc_b.md", 2, "战令系统 > 价格", "## 价格\n高级版售价68元。", 18, "hash_bp1", {}),
        ]
    )
    state["children"].append(
        {
            "chunk_id": "doc_b.md#0",
            "namespace": "prod",
            "doc_id": "doc_b.md",
            "parent_id": "doc_b.md#P1",
            "chunk_index": 0,
            "heading_path": "战令系统 > 价格",
            "content": "高级版售价68元。",
            "search_text": "战令系统 > 价格 高级版售价68元。 别名: 通行证特权 大月卡",
            "content_hash": "ch_b0",
            "dense_sim": 0.45,
            "metadata": {"chapter_id": "doc_b.md#P1"},
        }
    )

    bm25_cfg = RetrievalConfig.production_default()
    bm25_cfg.enable_dense = False
    bm25_cfg.enable_bm25 = True
    bm25_cfg.enable_rerank = False
    bm25_cfg.min_score = 0.0

    second = retriever.retrieve_structured("通行证特权多少钱", bm25_cfg, refusal_threshold=0.01)
    assert retriever.loaded_revision == 2
    assert retriever.chunk_count == 4
    assert any(c["doc_id"] == "doc_b.md" for c in second["chunks"])


def test_hybrid_retriever_parent_miss_fallback_prevents_keyerror() -> None:
    state = _sample_pg_state()
    state["children"][0]["parent_id"] = "doc_a.md#TRANSIENT"
    state["children"][0]["metadata"]["chapter_id"] = "doc_a.md#TRANSIENT"
    pool = _FakeReadOnlyPool(_make_pg_handler(state))
    p_store = _TransientParentStore()
    retriever = PgVectorHybridRetriever(pg_pool=pool, parent_store=p_store, embed_model=FakeEmbedModel())

    cfg = RetrievalConfig.production_default()
    cfg.enable_rerank = False
    cfg.min_score = 0.0
    cfg.expand = "section"

    out = retriever.retrieve_structured("月卡权益", cfg, refusal_threshold=0.01)
    assert p_store.miss_calls.count("doc_a.md#TRANSIENT") == 1
    assert any("回源补齐的父块全文" in c["expanded_text"] for c in out["chunks"])

    state["children"][0]["parent_id"] = "doc_a.md#DELETED"
    state["children"][0]["metadata"]["chapter_id"] = "doc_a.md#DELETED"
    state["revision"] = 2
    fallback_out = retriever.retrieve_structured("月卡权益", cfg, refusal_threshold=0.01)
    assert any(c["expanded_text"] == "购买后每日返还100钻石。" for c in fallback_out["chunks"])


@pytest.mark.asyncio
async def test_doc_service_forwards_optional_index_namespace() -> None:
    state = _sample_pg_state()
    state["namespaces"] = {"prod", "exp"}
    state["children"].append(
        {
            "chunk_id": "doc_exp.md#0",
            "namespace": "exp",
            "doc_id": "doc_exp.md",
            "parent_id": "doc_exp.md#P1",
            "chunk_index": 0,
            "heading_path": "实验规则 > 灰度",
            "content": "实验命名空间专用内容。",
            "search_text": "实验规则 > 灰度 实验命名空间专用内容。",
            "content_hash": "ch_exp",
            "dense_sim": 0.95,
            "metadata": {},
        }
    )
    pool = _FakeReadOnlyPool(_make_pg_handler(state))
    parent_store = PostgresParentStore(pg_pool=pool)
    retriever = PgVectorHybridRetriever(pg_pool=pool, parent_store=parent_store, embed_model=FakeEmbedModel())
    service = DocService(parent_store=parent_store, retriever=retriever)

    service._config_store = type(
        "_CfgStore",
        (),
        {
            "get_config": lambda self: type(
                "_Payload",
                (),
                {
                    "model_dump": lambda self, **_kw: {
                        **RetrievalConfig.production_default().to_safe_dict(),
                        "enable_rerank": False,
                        "min_score": 0.0,
                    },
                    "refusal_top1_threshold": 0.01,
                },
            )()
        },
    )()

    exp_res = await service.search_game_docs("灰度内容", index_namespace="exp")
    assert exp_res.chunks[0].doc_id == "doc_exp.md"
    prod_res = await service.search_game_docs("月卡")
    assert prod_res.chunks[0].doc_id == "doc_a.md"


def test_internal_embed_loopback_guard(tmp_path: Path) -> None:
    state = _sample_pg_state()

    with TestClient(_build_pg_test_app(tmp_path, state), client=("10.0.0.8", 50000)) as remote_client:
        denied = remote_client.post("/internal/embed", json={"texts": ["hello"]})
        assert denied.status_code == 403
        assert denied.json()["error"] == "forbidden_internal_access"

    with TestClient(_build_pg_test_app(tmp_path, state), client=("127.0.0.1", 50000)) as local_client:
        embed_resp = local_client.post("/internal/embed", json={"texts": ["月卡权益", "战令价格"]})
        assert embed_resp.status_code == 200
        body = embed_resp.json()
        assert body["model"] == "BAAI/bge-m3"
        assert body["dim"] == FakeEmbedModel._DIM
        assert len(body["vectors"]) == 2
        too_many = local_client.post("/internal/embed", json={"texts": ["x"] * (EMBED_MAX_TEXTS_PER_BATCH + 1)})
        assert too_many.status_code == 422

    with TestClient(_build_pg_test_app(tmp_path, state), client=("::1", 50000)) as ipv6_client:
        ok_v6 = ipv6_client.post("/internal/embed", json={"texts": []})
        assert ok_v6.status_code == 200
        assert ok_v6.json() == {"vectors": [], "model": "BAAI/bge-m3", "dim": 0}


def test_enhanced_health_and_admin_reload(tmp_path: Path) -> None:
    state = _sample_pg_state()
    app = _build_pg_test_app(tmp_path, state, admin_token="tok-123")

    with TestClient(app, client=("127.0.0.1", 50000)) as client:
        reload_resp = client.post("/admin/reload", headers={"X-Admin-Token": "tok-123"})
        assert reload_resp.status_code == 200
        assert reload_resp.json()["loaded_revision"] == 1

        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        health = health_resp.json()
        assert health["vector_backend"] == "pgvector"
        assert health["embedding_model"] == "BAAI/bge-m3"
        assert health["loaded_revision"] == 1
        assert health["doc_count"] == 2
        assert health["chunk_count"] == 3
