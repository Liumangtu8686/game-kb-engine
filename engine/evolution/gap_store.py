"""轻量知识盲区与故障清单 knowledge_gaps.jsonl 持久化存储。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
import uuid

from engine.evolution.schemas import (
    KnowledgeGapCreateRequest,
    KnowledgeGapRecord,
)
from engine.exceptions import LLMAppError

_PREVIEW_MAX_CHARS = 240


class BaseKnowledgeGapStore(ABC):
    """知识盲区记录抽象存储接口。"""

    @abstractmethod
    def append_gap(self, req: KnowledgeGapCreateRequest) -> KnowledgeGapRecord:
        """追加一条知识盲区或检索/查库异常记录（按 request_id+trigger 去重）。"""

    @abstractmethod
    def list_gaps(self, status: str = "") -> tuple[list[KnowledgeGapRecord], int, int]:
        """按状态筛选盲区列表，返回 (过滤后列表, 总数, 未解决数)。"""

    @abstractmethod
    def resolve_gap(self, gap_id: str, resolved_note: str = "") -> KnowledgeGapRecord:
        """将指定盲区标记为已解决。"""


class JsonlKnowledgeGapStore(BaseKnowledgeGapStore):
    """基于 JSONL 文件的轻量团队盲区清单存储。"""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def append_gap(self, req: KnowledgeGapCreateRequest) -> KnowledgeGapRecord:
        now = datetime.now(timezone.utc)
        with self._lock:
            records = self._read_all()
            if req.request_id:
                existing = next(
                    (r for r in records if r.request_id == req.request_id and r.trigger == req.trigger),
                    None,
                )
                if existing is not None:
                    return existing

            record = KnowledgeGapRecord(
                gap_id=f"gap_{uuid.uuid4().hex[:10]}",
                question=req.question.strip(),
                trigger=req.trigger,
                reason=req.reason.strip(),
                answer_preview=(req.answer_preview or "").strip()[:_PREVIEW_MAX_CHARS],
                request_id=req.request_id.strip(),
                mode=req.mode.strip(),
                intent=req.intent.strip(),
                top1_score=float(req.top1_score),
                status="open",
                resolved_note="",
                created_at=now,
                updated_at=now,
            )
            records.append(record)
            self._write_all(records)
            return record

    def list_gaps(self, status: str = "") -> tuple[list[KnowledgeGapRecord], int, int]:
        with self._lock:
            records = self._read_all()
        total = len(records)
        open_count = sum(1 for item in records if item.status == "open")
        clean_status = (status or "").strip().lower()
        filtered = (
            [item for item in records if item.status == clean_status]
            if clean_status in ("open", "resolved")
            else records
        )
        filtered_sorted = sorted(filtered, key=lambda x: x.created_at, reverse=True)
        return filtered_sorted, total, open_count

    def resolve_gap(self, gap_id: str, resolved_note: str = "") -> KnowledgeGapRecord:
        now = datetime.now(timezone.utc)
        with self._lock:
            records = self._read_all()
            updated_rec: KnowledgeGapRecord | None = None
            new_records: list[KnowledgeGapRecord] = []
            for item in records:
                if item.gap_id == gap_id:
                    updated_rec = item.model_copy(
                        update={
                            "status": "resolved",
                            "resolved_note": (resolved_note or item.resolved_note).strip(),
                            "updated_at": now,
                        }
                    )
                    new_records.append(updated_rec)
                else:
                    new_records.append(item)
            if updated_rec is None:
                raise LLMAppError(f"盲区记录 {gap_id} 不存在", code="gap_not_found", status_code=404)
            self._write_all(new_records)
            return updated_rec

    def _read_all(self) -> list[KnowledgeGapRecord]:
        if not self._path.exists():
            return []
        items: list[KnowledgeGapRecord] = []
        for raw_line in self._path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            items.append(KnowledgeGapRecord.model_validate_json(line))
        return items

    def _write_all(self, records: list[KnowledgeGapRecord]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = "\n".join(
            json.dumps(rec.model_dump(mode="json"), ensure_ascii=False) for rec in records
        )
        if payload:
            payload += "\n"
        tmp_path = self._path.with_suffix(".jsonl.tmp")
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, self._path)
