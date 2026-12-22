"""PgVectorIndexWriter 与 RemoteOrLocalEmbeddingProvider 单元测试（Mock PG Pool & HTTP）。"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator, Sequence

import httpx
import pytest

from engine.ingestion.chunker import MarkdownDocChunker
from engine.ingestion.interfaces import BaseEmbeddingProvider
from engine.ingestion.pgvector_writer import PgVectorIndexWriter, RemoteOrLocalEmbeddingProvider


class _StubLocalEmbedder(BaseEmbeddingProvider):
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [[0.5, 0.5, float(len(t) % 5)] for t in texts]


class _FakePgCursor:
    def __init__(self, state: dict[str, Any]) -> None:
        self._state = state
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _FakePgCursor:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str, params: Any = None) -> None:
        self._state["queries"].append((sql.strip().splitlines()[0], params))
        if "FROM chunk_annotations" in sql:
            doc_id = params[0]
            self._rows = [
                (
                    a["annotation_id"], a["doc_id"], a["heading_path"], a["content_hash"],
                    a["aliases"], a["linked_db_tables"], a["is_ignored"], a["custom_notes"], a["status"],
                )
                for a in self._state["annotations"]
                if a["doc_id"] == doc_id and ("status = 'active'" not in sql or a["status"] == "active")
            ]
            return
        if "FROM documents" in sql and "frontmatter" in sql:
            fm = self._state["documents"].get(params[0], {}).get("frontmatter", {})
            self._rows = [(fm,)] if fm else []
            return
        if "DELETE FROM child_chunks" in sql:
            ns, doc_id = params
            self._state["child_chunks"] = [
                r for r in self._state["child_chunks"] if not (r["ns"] == ns and r["doc_id"] == doc_id)
            ]
            self._rows = []
            return
        if "DELETE FROM documents" in sql:
            ids = set(params[0])
            for did in ids:
                self._state["documents"].pop(did, None)
            self._state["child_chunks"] = [r for r in self._state["child_chunks"] if r["doc_id"] not in ids]
            self._rows = []
            return
        if "UPDATE golden_qa" in sql:
            self._rows = [(qa_id,) for qa_id in self._state["stale_targets"]]
            return
        if "UPDATE kb_state" in sql:
            ns = params[0]
            self._state["kb_state"][ns] = self._state["kb_state"].get(ns, 0) + 1
            self._rows = []
            return
        if "INSERT INTO documents" in sql:
            did = params[0]
            self._state["documents"][did] = {"frontmatter": params[6].obj if hasattr(params[6], "obj") else params[6]}
        self._rows = []

    def executemany(self, sql: str, seq_params: Sequence[tuple[Any, ...]]) -> None:
        if "INSERT INTO child_chunks" in sql:
            for row in seq_params:
                self._state["child_chunks"].append(
                    {
                        "chunk_id": row[0],
                        "ns": row[1],
                        "doc_id": row[2],
                        "parent_id": row[3],
                        "heading_path": row[5],
                        "content": row[6],
                        "search_text": row[7],
                        "content_hash": row[8],
                        "embedding_model": row[9],
                        "embedding_str": row[10],
                        "metadata": row[11].obj if hasattr(row[11], "obj") else row[11],
                    }
                )

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None


class _FakePgConn:
    def __init__(self, state: dict[str, Any]) -> None:
        self._state = state

    def __enter__(self) -> _FakePgConn:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self._state["tx_count"] += 1
        yield

    def cursor(self) -> _FakePgCursor:
        return _FakePgCursor(self._state)


class _FakePgPool:
    def __init__(self) -> None:
        self.state: dict[str, Any] = {
            "queries": [],
            "annotations": [],
            "documents": {},
            "child_chunks": [],
            "kb_state": {"prod": 0},
            "stale_targets": ["qa_1"],
            "tx_count": 0,
        }

    @contextmanager
    def connection(self) -> Iterator[_FakePgConn]:
        yield _FakePgConn(self.state)


def test_remote_or_local_embedding_provider_remote_and_fallback() -> None:
    def _ok_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/embed"
        return httpx.Response(200, json={"vectors": [[0.1, 0.9], [0.2, 0.8]], "model": "BAAI/bge-m3", "dim": 2})

    remote_client = httpx.Client(transport=httpx.MockTransport(_ok_handler))
    local = _StubLocalEmbedder()
    provider = RemoteOrLocalEmbeddingProvider(
        model_name="BAAI/bge-m3",
        embed_remote_enabled=True,
        local_provider=local,
        http_client=remote_client,
    )
    assert provider.encode(["a", "b"]) == [[0.1, 0.9], [0.2, 0.8]]
    assert local.calls == []

    def _fail_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("8790 offline", request=request)

    offline_client = httpx.Client(transport=httpx.MockTransport(_fail_handler))
    fallback_provider = RemoteOrLocalEmbeddingProvider(
        model_name="BAAI/bge-m3",
        embed_remote_enabled=True,
        local_provider=local,
        http_client=offline_client,
    )
    vecs = fallback_provider.encode(["fallback text"])
    assert len(vecs) == 1
    assert local.calls == [["fallback text"]]


def test_pgvector_writer_single_tx_aliases_ignore_and_revision() -> None:
    pool = _FakePgPool()
    md = (
        "---\nversion: V2\nsystem_module: shop\n---\n"
        "# 商店系统\n\n"
        "## 修改记录\n<!-- chunk:ignore -->\n2026-01-01 修订。\n\n"
        "## 首充礼包\n首次充值获得双倍钻石。\n> 图示说明：待看图补充——ui.png\n"
    )
    bundle = MarkdownDocChunker(min_chars=5, target_chars=50).parse("shop.md", "shop/shop.md", md)
    target_child = [c for c in bundle.children if not c.is_ignored][0]
    pool.state["annotations"].append(
        {
            "annotation_id": "ann_1",
            "doc_id": "shop.md",
            "heading_path": target_child.heading_path,
            "content_hash": target_child.content_hash,
            "aliases": ["首冲", "第一笔充值"],
            "linked_db_tables": ["cfg_recharge_first"],
            "is_ignored": False,
            "custom_notes": "策划备注",
            "status": "active",
        }
    )

    writer = PgVectorIndexWriter(
        embedding_provider=_StubLocalEmbedder(),
        index_namespace="prod",
        pg_pool=pool,
    )
    stale_count = writer.upsert_bundle_acid(bundle, doc_metadata={"owner": "策划A"})
    assert stale_count == 1
    assert pool.state["tx_count"] == 1
    assert pool.state["kb_state"]["prod"] == 1
    assert len(pool.state["child_chunks"]) == 1

    saved = pool.state["child_chunks"][0]
    assert saved["ns"] == "prod"
    assert saved["embedding_str"].startswith("[")
    assert "首冲" in saved["search_text"]
    assert "待看图补充" not in saved["search_text"]
    assert saved["metadata"]["linked_db_tables"] == ["cfg_recharge_first"]
    assert saved["metadata"]["doc_metadata"]["owner"] == "策划A"
    assert saved["metadata"]["uncaptioned_image_count"] == 1

    deleted_stale = writer.delete_doc_acid("shop.md")
    assert deleted_stale == 1
    assert pool.state["child_chunks"] == []
    assert pool.state["kb_state"]["prod"] == 2
