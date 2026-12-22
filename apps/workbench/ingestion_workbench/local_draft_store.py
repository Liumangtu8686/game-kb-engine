"""本地 JSON 持久化回退实现（STORAGE_BACKEND=local 与单测共用，无 PG 依赖）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
import uuid

from engine.config import (
    ANNOTATION_ID_PREFIX,
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_INDEX_NAMESPACE,
    DEFAULT_RUNS_LIMIT,
    DEFAULT_VECTOR_BACKEND,
    AnnotationStatus,
    DraftStatus,
)
from engine.exceptions import DraftNotFoundError, LLMAppError
from apps.workbench.ingestion_workbench.schemas import (
    ChunkAnnotationInput,
    ChunkAnnotationRecord,
    DraftSummary,
    ImagePatchItem,
    IngestionRunItem,
    KBStateSummary,
    OnlineDocSummary,
)


def resolve_annotation_inheritance(
    doc_id: str,
    heading_path: str,
    content_hash: str,
    stored_records: list[ChunkAnnotationRecord],
) -> ChunkAnnotationRecord | None:
    """按 (doc_id, heading_path, content_hash) 解析切块标注继承状态。"""
    candidates = [r for r in stored_records if r.doc_id == doc_id and r.heading_path == heading_path]
    if not candidates:
        return None
    for rec in candidates:
        if rec.content_hash == content_hash:
            return rec.model_copy(
                update={
                    "status": AnnotationStatus.ACTIVE,
                    "inheritance_state": "inherited_active",
                }
            )
    latest = max(candidates, key=lambda item: item.updated_at or datetime.min.replace(tzinfo=timezone.utc))
    return latest.model_copy(
        update={
            "content_hash": content_hash,
            "status": AnnotationStatus.NEEDS_RECONFIRM,
            "inheritance_state": "needs_reconfirm",
        }
    )


class BaseDraftWorkbenchStore(ABC):
    """文档清洗审核工作台存储抽象接口。"""

    @abstractmethod
    async def create_draft(self, draft: DraftSummary) -> DraftSummary:
        """创建入库审核草稿记录。"""

    @abstractmethod
    async def get_draft(self, draft_id: str) -> DraftSummary | None:
        """按 draft_id 查询单个草稿。"""

    @abstractmethod
    async def list_drafts(self, status: DraftStatus | None = None) -> list[DraftSummary]:
        """按状态过滤并列出草稿。"""

    @abstractmethod
    async def update_draft(self, draft: DraftSummary) -> DraftSummary:
        """更新草稿记录。"""

    @abstractmethod
    async def lookup_annotations_for_doc(self, doc_id: str) -> list[ChunkAnnotationRecord]:
        """查询某文档的历史切块标注。"""

    @abstractmethod
    async def save_annotations(
        self,
        doc_id: str,
        items: list[ChunkAnnotationInput],
    ) -> list[ChunkAnnotationRecord]:
        """批量保存或更新切块业务标注（置为 active）。"""

    @abstractmethod
    async def list_online_docs(
        self,
        keyword: str = "",
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> list[OnlineDocSummary]:
        """列出线上已入库文档摘要。"""

    @abstractmethod
    async def get_online_doc(
        self,
        doc_id: str,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> OnlineDocSummary | None:
        """查询单个线上文档摘要。"""

    @abstractmethod
    async def list_ingestion_runs(self, limit: int = DEFAULT_RUNS_LIMIT) -> list[IngestionRunItem]:
        """列出入库同步批次记录。"""

    @abstractmethod
    async def get_kb_state(self, index_namespace: str = DEFAULT_INDEX_NAMESPACE) -> KBStateSummary:
        """查询知识库命名空间 revision 与模型状态。"""


class LocalDraftWorkbenchStore(BaseDraftWorkbenchStore):
    """基于本地 JSON 文件的工作台存储（供 local 模式开发与无 PG 测试使用）。"""

    def __init__(self, state_path: Path) -> None:
        self._path = state_path
        self._lock = asyncio.Lock()

    def _read_state_sync(self) -> dict[str, Any]:
        if not self._path.exists():
            return {"drafts": [], "annotations": [], "online_docs": [], "runs": [], "kb_state": {}}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise LLMAppError(f"读取本地工作台状态失败: {exc}", code="workbench_io_error") from exc
        return data if isinstance(data, dict) else {}

    def _write_state_sync(self, state: dict[str, Any]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(self._path)

    async def create_draft(self, draft: DraftSummary) -> DraftSummary:
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
            drafts = state.setdefault("drafts", [])
            drafts.append(draft.model_dump(mode="json"))
            await asyncio.to_thread(self._write_state_sync, state)
        return draft

    async def get_draft(self, draft_id: str) -> DraftSummary | None:
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
        for raw in state.get("drafts", []):
            if raw.get("draft_id") == draft_id:
                return DraftSummary.model_validate(raw)
        return None

    async def list_drafts(self, status: DraftStatus | None = None) -> list[DraftSummary]:
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
        items = [DraftSummary.model_validate(raw) for raw in state.get("drafts", [])]
        if status is not None:
            items = [d for d in items if d.status == status]
        return sorted(items, key=lambda d: d.updated_at, reverse=True)

    async def update_draft(self, draft: DraftSummary) -> DraftSummary:
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
            drafts = state.setdefault("drafts", [])
            for idx, raw in enumerate(drafts):
                if raw.get("draft_id") == draft.draft_id:
                    drafts[idx] = draft.model_dump(mode="json")
                    await asyncio.to_thread(self._write_state_sync, state)
                    return draft
        raise DraftNotFoundError(draft.draft_id)

    async def lookup_annotations_for_doc(self, doc_id: str) -> list[ChunkAnnotationRecord]:
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
        records = [
            ChunkAnnotationRecord.model_validate(raw)
            for raw in state.get("annotations", [])
            if raw.get("doc_id") == doc_id
        ]
        return sorted(records, key=lambda r: r.updated_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)

    async def save_annotations(
        self,
        doc_id: str,
        items: list[ChunkAnnotationInput],
    ) -> list[ChunkAnnotationRecord]:
        if not items:
            return []
        now = datetime.now(timezone.utc)
        saved: list[ChunkAnnotationRecord] = []
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
            existing = state.setdefault("annotations", [])
            key_to_idx = {
                (r.get("doc_id"), r.get("heading_path"), r.get("content_hash")): idx
                for idx, r in enumerate(existing)
            }
            for item in items:
                key = (doc_id, item.heading_path, item.content_hash)
                ann_id = (
                    existing[key_to_idx[key]].get("annotation_id")
                    if key in key_to_idx
                    else f"{ANNOTATION_ID_PREFIX}{uuid.uuid4().hex[:12]}"
                )
                rec = ChunkAnnotationRecord(
                    annotation_id=str(ann_id),
                    doc_id=doc_id,
                    heading_path=item.heading_path,
                    content_hash=item.content_hash,
                    aliases=list(item.aliases),
                    linked_db_tables=list(item.linked_db_tables),
                    is_ignored=item.is_ignored,
                    custom_notes=item.custom_notes,
                    status=AnnotationStatus.ACTIVE,
                    updated_at=now,
                    inheritance_state="inherited_active",
                )
                if key in key_to_idx:
                    existing[key_to_idx[key]] = rec.model_dump(mode="json")
                else:
                    key_to_idx[key] = len(existing)
                    existing.append(rec.model_dump(mode="json"))
                saved.append(rec)
            await asyncio.to_thread(self._write_state_sync, state)
        return saved

    async def list_online_docs(
        self,
        keyword: str = "",
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> list[OnlineDocSummary]:
        _ = index_namespace
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
        docs = [OnlineDocSummary.model_validate(raw) for raw in state.get("online_docs", [])]
        kw = keyword.strip().lower()
        if kw:
            docs = [d for d in docs if kw in d.doc_id.lower() or kw in d.system_module.lower()]
        return docs

    async def get_online_doc(
        self,
        doc_id: str,
        index_namespace: str = DEFAULT_INDEX_NAMESPACE,
    ) -> OnlineDocSummary | None:
        docs = await self.list_online_docs(index_namespace=index_namespace)
        return next((d for d in docs if d.doc_id == doc_id), None)

    async def list_ingestion_runs(self, limit: int = DEFAULT_RUNS_LIMIT) -> list[IngestionRunItem]:
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
        runs = [IngestionRunItem.model_validate(raw) for raw in state.get("runs", [])]
        return runs[:limit]

    async def get_kb_state(self, index_namespace: str = DEFAULT_INDEX_NAMESPACE) -> KBStateSummary:
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
        kb_raw = state.get("kb_state", {}).get(index_namespace)
        if isinstance(kb_raw, dict):
            return KBStateSummary.model_validate(kb_raw)
        return KBStateSummary(
            vector_backend=DEFAULT_VECTOR_BACKEND,
            index_namespace=index_namespace,
            revision=0,
            embedding_model=DEFAULT_EMBEDDING_MODEL,
        )

    async def seed_online_doc(self, doc: OnlineDocSummary) -> None:
        """测试与本地调试辅助：写入一条模拟线上文档。"""
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
            docs = [d for d in state.get("online_docs", []) if d.get("doc_id") != doc.doc_id]
            docs.append(doc.model_dump(mode="json"))
            state["online_docs"] = docs
            await asyncio.to_thread(self._write_state_sync, state)

    async def seed_run(self, run: IngestionRunItem) -> None:
        """测试与本地调试辅助：写入一条模拟入库批次记录。"""
        async with self._lock:
            state = await asyncio.to_thread(self._read_state_sync)
            runs = state.setdefault("runs", [])
            runs.insert(0, run.model_dump(mode="json"))
            await asyncio.to_thread(self._write_state_sync, state)
