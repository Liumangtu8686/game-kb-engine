"""ingestion 测试公共夹具（Mock PG Store、Fake psycopg_pool、Mock Vector Writer）。"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Sequence

import pytest

from engine.ingestion.interfaces import BaseIngestionStore, BaseVectorIndexWriter
from engine.ingestion.schemas import (
    ChildChunkRecord,
    DocumentRecord,
    ExistingDocState,
    GoldenQAStaleSnapshot,
    IngestionRunRecord,
    IngestionRunStatus,
    ParsedDocumentBundle,
    TransactionSnapshot,
)


class InMemoryGoldenQA:
    """内存模拟 golden_qa 行，用于校验窄字段标旧逻辑。"""

    def __init__(
        self,
        qa_id: str,
        source_doc_id: str = "",
        linked_doc_ids: list[str] | None = None,
        is_stale: bool = False,
        status: str = "active",
        stale_reason: str = "",
        version: int = 1,
    ) -> None:
        self.qa_id = qa_id
        self.source_doc_id = source_doc_id
        self.linked_doc_ids = list(linked_doc_ids or [])
        self.is_stale = is_stale
        self.status = status
        self.stale_reason = stale_reason
        self.version = version


class InMemoryIngestionStore(BaseIngestionStore):
    """用于 IncrementalSyncService 单元测试的内存事务存储。"""

    def __init__(self, golden_qas: list[InMemoryGoldenQA] | None = None) -> None:
        self.documents: dict[str, ParsedDocumentBundle] = {}
        self.runs: dict[str, IngestionRunRecord] = {}
        self.golden_qas: dict[str, InMemoryGoldenQA] = {
            qa.qa_id: qa for qa in (golden_qas or [])
        }
        self.apply_calls = 0
        self.rollback_calls = 0

    def list_active_documents(self) -> dict[str, ExistingDocState]:
        out: dict[str, ExistingDocState] = {}
        for doc_id, bundle in self.documents.items():
            out[doc_id] = ExistingDocState(
                doc_id=doc_id,
                rel_path=bundle.document.rel_path,
                doc_hash=bundle.document.doc_hash,
                status=bundle.document.status,
                version=bundle.document.version,
                parent_hashes={p.parent_id: p.content_hash for p in bundle.parents},
                child_hashes={m.child_id: m.content_hash for m in bundle.mappings},
            )
        return out

    def apply_sync(
        self,
        run: IngestionRunRecord,
        upserts: Sequence[ParsedDocumentBundle],
        deleted_doc_ids: Sequence[str],
        changed_doc_ids: Sequence[str],
    ) -> TransactionSnapshot:
        self.apply_calls += 1
        self.runs[run.run_id] = deepcopy(run)
        affected_ids = [b.document.doc_id for b in upserts] + list(deleted_doc_ids)
        prev_bundles = [
            deepcopy(self.documents[did]) for did in affected_ids if did in self.documents
        ]
        prev_qas: list[GoldenQAStaleSnapshot] = []
        changed_set = set(changed_doc_ids)
        stale_count = 0

        for qa in self.golden_qas.values():
            linked = qa.source_doc_id in changed_set or any(
                d in changed_set for d in qa.linked_doc_ids
            )
            if linked and not qa.is_stale:
                prev_qas.append(
                    GoldenQAStaleSnapshot(
                        qa_id=qa.qa_id,
                        is_stale=qa.is_stale,
                        status=qa.status,
                        stale_reason=qa.stale_reason,
                        version=qa.version,
                    )
                )
                qa.is_stale = True
                if qa.status == "active":
                    qa.status = "stale"
                if not qa.stale_reason:
                    qa.stale_reason = "source_doc_changed"
                qa.version += 1
                stale_count += 1

        for did in deleted_doc_ids:
            self.documents.pop(did, None)
        for bundle in upserts:
            self.documents[bundle.document.doc_id] = deepcopy(bundle)

        return TransactionSnapshot(
            run_id=run.run_id,
            stale_qa_count=stale_count,
            previous_bundles=prev_bundles,
            previous_golden_qa=prev_qas,
        )

    def mark_run_status(
        self,
        run_id: str,
        status: IngestionRunStatus,
        error_message: str = "",
        finished_at: datetime | None = None,
    ) -> None:
        rec = self.runs[run_id]
        rec.status = status
        rec.error_message = error_message
        rec.finished_at = finished_at or datetime.now(timezone.utc)

    def rollback_sync(
        self,
        run_id: str,
        snapshot: TransactionSnapshot,
        added_doc_ids: Sequence[str],
        error_message: str,
    ) -> None:
        self.rollback_calls += 1
        for did in added_doc_ids:
            self.documents.pop(did, None)
        for bundle in snapshot.previous_bundles:
            self.documents[bundle.document.doc_id] = deepcopy(bundle)
        for qa_snap in snapshot.previous_golden_qa:
            qa = self.golden_qas[qa_snap.qa_id]
            qa.is_stale = qa_snap.is_stale
            qa.status = qa_snap.status
            qa.stale_reason = qa_snap.stale_reason
            qa.version = qa_snap.version
        self.mark_run_status(run_id, IngestionRunStatus.ROLLED_BACK, error_message=error_message)

    def record_run(self, run: IngestionRunRecord) -> None:
        self.runs[run.run_id] = deepcopy(run)


class MockVectorIndexWriter(BaseVectorIndexWriter):
    """支持注入故障的 Mock 向量写入器。"""

    def __init__(self, fail_on_doc_id: str | None = None) -> None:
        self.chunks_by_doc: dict[str, list[ChildChunkRecord]] = {}
        self.fail_on_doc_id = fail_on_doc_id
        self.upsert_calls: list[str] = []
        self.delete_calls: list[str] = []

    def upsert_chunks(self, doc_id: str, children: Sequence[ChildChunkRecord]) -> None:
        self.upsert_calls.append(doc_id)
        if self.fail_on_doc_id == doc_id:
            raise RuntimeError(f"simulated vector upsert error for {doc_id}")
        self.chunks_by_doc[doc_id] = [deepcopy(c) for c in children]

    def delete_doc_chunks(self, doc_id: str) -> None:
        self.delete_calls.append(doc_id)
        if self.fail_on_doc_id == doc_id:
            raise RuntimeError(f"simulated vector delete error for {doc_id}")
        self.chunks_by_doc.pop(doc_id, None)


@pytest.fixture()
def memory_store() -> InMemoryIngestionStore:
    return InMemoryIngestionStore()


@pytest.fixture()
def mock_vector_writer() -> MockVectorIndexWriter:
    return MockVectorIndexWriter()
