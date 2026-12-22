"""ChromaVectorIndexWriter 与 CLI 向量后端注入单元测试。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Sequence

import chromadb
import pytest

from engine.ingestion.chunker import MarkdownDocChunker, compute_content_hash
from engine.ingestion.cli import _create_vector_writer
from engine.ingestion.config import (
    DEFAULT_CHROMA_INDICES_ROOT,
    DEFAULT_CHROMA_LEGACY_DIR,
    DEFAULT_EMBEDDING_MODEL,
    LEGACY_EMBEDDING_MODEL,
    VECTOR_BACKEND_CHROMA,
    VECTOR_BACKEND_NOOP,
    IngestionSettings,
)
from engine.ingestion.exceptions import VectorIndexWriteError
from engine.ingestion.interfaces import BaseEmbeddingProvider, BaseIngestionStore, NoopVectorIndexWriter
from engine.ingestion.pgvector_writer import PgVectorIndexWriter
from engine.ingestion.qa_checker import MarkdownIngestionQAChecker
from engine.ingestion.schemas import (
    ChildChunkRecord,
    ExistingDocState,
    IngestionRunRecord,
    IngestionRunStatus,
    ParsedDocumentBundle,
    TransactionSnapshot,
)
from engine.ingestion.sync_service import IncrementalSyncService
from engine.ingestion.vector_writer import ChromaVectorIndexWriter, resolve_chroma_dir


class _FakeEmbeddingProvider(BaseEmbeddingProvider):
    """确定性轻量向量编码器，用于离线单测替代真实大模型。"""

    def __init__(self, fail_once: bool = False) -> None:
        self.calls: list[list[str]] = []
        self.fail_once = fail_once

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.fail_once:
            self.fail_once = False
            raise RuntimeError("mock embedder down")
        return [[float(idx + 1), float(len(t) % 17 + 1), 0.5, 0.25] for idx, t in enumerate(texts)]


class _MemorySyncStore(BaseIngestionStore):
    """内存 PG 存储替身，验证增量同步端到端串联真实 Chroma 写入。"""

    def __init__(self) -> None:
        self.docs: dict[str, ExistingDocState] = {}
        self.bundles: dict[str, ParsedDocumentBundle] = {}
        self.runs: dict[str, IngestionRunRecord] = {}

    def list_active_documents(self) -> dict[str, ExistingDocState]:
        return dict(self.docs)

    def apply_sync(
        self,
        run: IngestionRunRecord,
        upserts: Sequence[ParsedDocumentBundle],
        deleted_doc_ids: Sequence[str],
        changed_doc_ids: Sequence[str],
    ) -> TransactionSnapshot:
        prev = [self.bundles[d] for d in changed_doc_ids if d in self.bundles]
        for did in deleted_doc_ids:
            self.docs.pop(did, None)
            self.bundles.pop(did, None)
        for bundle in upserts:
            doc = bundle.document
            self.docs[doc.doc_id] = ExistingDocState(
                doc_id=doc.doc_id,
                rel_path=doc.rel_path,
                doc_hash=doc.doc_hash,
            )
            self.bundles[doc.doc_id] = bundle
        self.runs[run.run_id] = run
        return TransactionSnapshot(run_id=run.run_id, previous_bundles=prev, stale_qa_count=0)

    def mark_run_status(
        self,
        run_id: str,
        status: IngestionRunStatus,
        error_message: str = "",
        finished_at: datetime | None = None,
    ) -> None:
        if run_id in self.runs:
            self.runs[run_id].status = status
            self.runs[run_id].error_message = error_message

    def rollback_sync(
        self,
        run_id: str,
        snapshot: TransactionSnapshot,
        added_doc_ids: Sequence[str],
        error_message: str,
    ) -> None:
        self.mark_run_status(run_id, IngestionRunStatus.ROLLED_BACK, error_message)

    def record_run(self, run: IngestionRunRecord) -> None:
        self.runs[run.run_id] = run


def _make_child(doc_id: str, idx: int, content: str) -> ChildChunkRecord:
    return ChildChunkRecord(
        child_id=f"{doc_id}#{idx}",
        parent_id=f"{doc_id}#S1",
        doc_id=doc_id,
        chunk_index=idx,
        heading_path="测试文档 > 第一节",
        content=content,
        char_len=len(content),
        content_hash=compute_content_hash(content),
        chapter_id=f"{doc_id}#C1",
        section_ids=[f"{doc_id}#S1"],
    )


def test_resolve_chroma_dir_matches_rag_core_convention(tmp_path: Path) -> None:
    assert resolve_chroma_dir(LEGACY_EMBEDDING_MODEL) == DEFAULT_CHROMA_LEGACY_DIR
    assert resolve_chroma_dir(DEFAULT_EMBEDDING_MODEL) == DEFAULT_CHROMA_INDICES_ROOT / "BAAI__bge-m3"
    assert resolve_chroma_dir(DEFAULT_EMBEDDING_MODEL, explicit_dir=tmp_path) == tmp_path


def test_chroma_writer_upsert_replace_and_delete(tmp_path: Path) -> None:
    embedder = _FakeEmbeddingProvider()
    writer = ChromaVectorIndexWriter(persist_dir=tmp_path, embedding_provider=embedder, batch_size=1)

    c0 = _make_child("01-test.md", 0, "| 字段 | 值 |\n| --- | --- |\n| HP | 100 |\n![图](a.png)")
    c1 = _make_child("01-test.md", 1, "该数值 待补充")
    other = _make_child("02-other.md", 0, "保留的其他文档内容")

    writer.upsert_chunks("01-test.md", [c0, c1])
    writer.upsert_chunks("02-other.md", [other])

    col = chromadb.PersistentClient(path=str(tmp_path)).get_collection("docs")
    res = col.get(where={"doc_id": "01-test.md"}, include=["metadatas", "documents"])
    assert set(res["ids"]) == {"01-test.md#0", "01-test.md#1"}
    meta_map = dict(zip(res["ids"], res["metadatas"]))
    assert meta_map["01-test.md#0"]["doc_parent_id"] == "01-test.md#DOC"
    assert meta_map["01-test.md#0"]["has_table"] is True
    assert meta_map["01-test.md#0"]["images"] == "a.png"
    assert meta_map["01-test.md#1"]["incomplete"] is True
    assert "[文档: 01-test | 路径: 测试文档 > 第一节]" in embedder.calls[0][0]

    writer.upsert_chunks("01-test.md", [_make_child("01-test.md", 0, "新版唯一切片")])
    replaced = col.get(where={"doc_id": "01-test.md"})
    assert replaced["ids"] == ["01-test.md#0"]

    writer.delete_doc_chunks("01-test.md")
    assert col.get(where={"doc_id": "01-test.md"})["ids"] == []
    assert col.get(where={"doc_id": "02-other.md"})["ids"] == ["02-other.md#0"]


def test_chroma_writer_raises_vector_index_write_error_on_failure(tmp_path: Path) -> None:
    writer = ChromaVectorIndexWriter(
        persist_dir=tmp_path,
        embedding_provider=_FakeEmbeddingProvider(fail_once=True),
    )
    with pytest.raises(VectorIndexWriteError):
        writer.upsert_chunks("01-err.md", [_make_child("01-err.md", 0, "正文")])


def test_sync_service_end_to_end_with_chroma_writer(tmp_path: Path) -> None:
    docs_dir = tmp_path / "docs"
    chroma_dir = tmp_path / "chroma"
    docs_dir.mkdir()
    doc_file = docs_dir / "01-combat.md"
    doc_file.write_text("# 战斗系统\n\n## 基础公式\n\n伤害等于攻击力减去防御力，测试验证通过。\n", encoding="utf-8")

    store = _MemorySyncStore()
    writer = ChromaVectorIndexWriter(persist_dir=chroma_dir, embedding_provider=_FakeEmbeddingProvider())
    service = IncrementalSyncService(
        chunker=MarkdownDocChunker(),
        qa_checker=MarkdownIngestionQAChecker(source_dir=docs_dir),
        store=store,
        vector_writer=writer,
    )

    s1 = service.sync(docs_dir)
    assert s1.diff.added == ["01-combat.md"]
    col = chromadb.PersistentClient(path=str(chroma_dir)).get_collection("docs")
    assert len(col.get(where={"doc_id": "01-combat.md"})["ids"]) >= 1

    doc_file.write_text("# 战斗系统\n\n## 基础公式\n\n伤害等于攻击力乘以暴击倍率。\n", encoding="utf-8")
    s2 = service.sync(docs_dir)
    assert s2.diff.modified == ["01-combat.md"]

    s3 = service.sync(docs_dir)
    assert s3.diff.added == [] and s3.diff.modified == [] and s3.diff.deleted == []

    doc_file.unlink()
    s4 = service.sync(docs_dir)
    assert s4.diff.deleted == ["01-combat.md"]
    assert col.get(where={"doc_id": "01-combat.md"})["ids"] == []


def test_cli_vector_writer_factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakePool:
        def close(self) -> None:
            return None

    monkeypatch.setattr("engine.ingestion.pgvector_writer.ConnectionPool", lambda **_: _FakePool())
    settings = IngestionSettings(INGESTION_CHROMA_DIR=tmp_path, DATABASE_URL="postgresql://u:p@localhost:5433/db")
    assert isinstance(_create_vector_writer(settings, True, False, None, None), NoopVectorIndexWriter)
    assert isinstance(_create_vector_writer(settings, False, True, None, None), NoopVectorIndexWriter)
    assert isinstance(
        _create_vector_writer(settings, False, False, VECTOR_BACKEND_NOOP, None),
        NoopVectorIndexWriter,
    )
    assert isinstance(
        _create_vector_writer(settings, False, False, VECTOR_BACKEND_CHROMA, None),
        ChromaVectorIndexWriter,
    )
    default_writer = _create_vector_writer(settings, False, False, None, None)
    assert isinstance(default_writer, PgVectorIndexWriter)
    default_writer.close()
