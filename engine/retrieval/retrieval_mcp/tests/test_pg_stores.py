"""retrieval_mcp 只读 PostgreSQL Store 单元测试（Mock 连接池，覆盖只读守卫与哈希防过期）。"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

import numpy as np
import pytest

from engine.retrieval.retrieval_mcp.exceptions import ReadOnlyStoreError
from engine.retrieval.retrieval_mcp.pg_golden_qa_store import PostgresGoldenQAStore
from engine.retrieval.retrieval_mcp.pg_parent_store import PostgresParentStore
from engine.retrieval.retrieval_mcp.pg_pool import mask_dsn
from engine.retrieval.retrieval_mcp.pg_retrieval_config_store import PostgresRetrievalConfigStore
from engine.retrieval.retrieval_mcp.schemas import (
    GoldenQACreateRequest,
    GoldenQAPatchRequest,
    GoldenQAStatus,
    RetrievalConfigPayload,
)


class _FakeCursor:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakeCursor:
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


class _FakeConn:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._handler)


class _FakePool:
    def __init__(self, handler: Any) -> None:
        self._handler = handler

    @contextmanager
    def connection(self) -> Iterator[_FakeConn]:
        yield _FakeConn(self._handler)


class _DummyEmbedModel:
    def encode(self, texts: list[str], normalize_embeddings: bool = True) -> np.ndarray:
        vecs = []
        for t in texts:
            if "月卡" in t:
                vecs.append([1.0, 0.0, 0.0])
            else:
                vecs.append([0.0, 1.0, 0.0])
        return np.asarray(vecs, dtype=np.float32)


def test_mask_dsn_hides_password() -> None:
    masked = mask_dsn("postgresql://doc_rag:super_secret@127.0.0.1:5432/doc_rag")
    assert "super_secret" not in masked
    assert "doc_rag:***@127.0.0.1:5432/doc_rag" in masked


def test_pg_parent_store_reads_and_reloads() -> None:
    invalidated = {"count": 0}

    class _FakeRegistry:
        def invalidate_cache(self) -> None:
            invalidated["count"] += 1

    def handler(sql: str, params: tuple[Any, ...] | None) -> list[tuple[Any, ...]]:
        if "FROM parent_chunks" in sql:
            return [
                ("a.md#DOC", "a.md", 0, "A", "全文内容", 4, "hash_v1", {"custom": 1}),
                ("a.md#H2#0", "a.md", 2, "A > 规则", "章节内容", 4, "hash_s1", {}),
            ]
        if "FROM documents" in sql and params == ("b.md",):
            return [("hash_b",)]
        return []

    store = PostgresParentStore(pg_pool=_FakePool(handler), registry=_FakeRegistry())
    parents = store.get_all_parents()
    assert len(parents) == 2
    assert parents["a.md#DOC"]["text"] == "全文内容"
    assert parents["a.md#DOC"]["custom"] == 1
    assert store.get_doc_hash("a.md") == "hash_v1"
    assert store.get_doc_hash("b.md") == "hash_b"
    assert store.get_doc_hash("missing.md") is None

    store.reload()
    assert invalidated["count"] == 2


def test_pg_retrieval_config_store_read_only_guard() -> None:
    now = datetime.now(timezone.utc)
    state = {"row": ({"embedding_model": "BAAI/bge-m3", "top_k": 7}, now)}

    def handler(sql: str, _params: tuple[Any, ...] | None) -> list[tuple[Any, ...]]:
        assert "FROM retrieval_configs" in sql
        return [state["row"]] if state["row"] is not None else []

    store = PostgresRetrievalConfigStore(pg_pool=_FakePool(handler))
    cfg = store.get_config()
    assert cfg.top_k == 7
    assert cfg.updated_at == now

    with pytest.raises(ReadOnlyStoreError):
        store.update_config(RetrievalConfigPayload())
    with pytest.raises(ReadOnlyStoreError):
        store.reset_config()


def test_pg_golden_qa_store_read_only_search_and_staleness() -> None:
    now = datetime.now(timezone.utc)
    doc_hashes = {"a.md": "hash_v1"}

    class _MockParentStore:
        def get_all_parents(self) -> dict[str, dict[str, Any]]:
            return {}

        def get_doc_hash(self, doc_id: str) -> str | None:
            return doc_hashes.get(doc_id)

        def reload(self) -> None:
            return None

    def handler(sql: str, _params: tuple[Any, ...] | None) -> list[tuple[Any, ...]]:
        if "COUNT(*)" in sql:
            return [(2, now, 3)]
        if "FROM golden_qa_doc_links" in sql:
            return [("gqa_1", "a.md", "hash_v1"), ("gqa_2", "a.md", "hash_old")]
        if "FROM golden_qa" in sql:
            return [
                ("gqa_1", "月卡最多累计几天？", "180天", "", "a.md", False, "active", "", "", 1, now, now),
                ("gqa_2", "月卡过期问题", "旧答案", "", "a.md", True, "stale", "doc_changed", "", 2, now, now),
            ]
        return []

    store = PostgresGoldenQAStore(
        pg_pool=_FakePool(handler),
        parent_store=_MockParentStore(),
        embed_model=_DummyEmbedModel(),
    )
    listed = store.list_records()
    assert listed.total == 2
    assert listed.active_count == 1
    assert listed.stale_count == 1

    res = store.search("月卡最多累计几天？", top_k=2, min_score=0.8)
    assert len(res.hits) == 1
    assert res.hits[0].qa_id == "gqa_1"

    # 文档哈希变更后，只读检索立即过滤掉过期项且不写库
    doc_hashes["a.md"] = "hash_v2"
    res_after = store.search("月卡最多累计几天？", top_k=2, min_score=0.8)
    assert res_after.hits == []

    with pytest.raises(ReadOnlyStoreError):
        store.create_record(GoldenQACreateRequest(question="q", verified_answer="a"))
    with pytest.raises(ReadOnlyStoreError):
        store.patch_record("gqa_1", GoldenQAPatchRequest(verified_answer="new"))
    with pytest.raises(ReadOnlyStoreError):
        store.delete_record("gqa_1")
