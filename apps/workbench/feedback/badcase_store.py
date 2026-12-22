"""Badcase 持久化存储抽象与本地 JSONL 实现（绝不自动写入黄金错题本）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
import logging
import os
from pathlib import Path
from uuid import uuid4

from engine.config import BadcaseStatus
from engine.schemas import BadcaseListResponse, BadcaseRecord

logger = logging.getLogger(__name__)


def _atomic_write_lines(target: Path, lines: list[str]) -> None:
    """使用临时文件 + os.replace 原子覆写 JSONL 文件。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_name(f"{target.name}.{uuid4().hex[:8]}.tmp")
    content = "\n".join(lines) + ("\n" if lines else "")
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, target)


def _sanitize_badcase(record: BadcaseRecord) -> BadcaseRecord:
    """确保存储实体中不包含任何 API Key，并保持字段清洁。"""
    safe_cfg = dict(record.trace.model_config_safe)
    if "api_key" in safe_cfg:
        safe_cfg["api_key"] = ""
    safe_trace = record.trace.model_copy(update={"model_config_safe": safe_cfg})
    return record.model_copy(update={"trace": safe_trace})


class BaseBadcaseStore(ABC):
    """Badcase 存储抽象基类。"""

    @abstractmethod
    async def list_badcases(self, status: BadcaseStatus | None = None) -> BadcaseListResponse:
        """列出 Badcase 队列（支持按状态筛选）。"""

    @abstractmethod
    async def get_badcase(self, badcase_id: str) -> BadcaseRecord | None:
        """按 ID 查询单条 Badcase。"""

    @abstractmethod
    async def create_badcase(self, record: BadcaseRecord) -> BadcaseRecord:
        """新增一条 pending 状态的 Badcase。"""

    @abstractmethod
    async def update_badcase(self, record: BadcaseRecord) -> BadcaseRecord:
        """更新已有 Badcase 状态与关联 ID。"""


class LocalBadcaseStore(BaseBadcaseStore):
    """基于 data_store/badcases.jsonl 的本地原子存储实现。"""

    def __init__(self, file_path: Path) -> None:
        self._file_path = file_path
        self._lock = asyncio.Lock()

    def _read_all_sync(self) -> list[BadcaseRecord]:
        if not self._file_path.exists():
            return []
        records: list[BadcaseRecord] = []
        for line_no, raw in enumerate(
            self._file_path.read_text(encoding="utf-8").splitlines(),
            start=1,
        ):
            line = raw.strip()
            if not line:
                continue
            try:
                records.append(BadcaseRecord.model_validate_json(line))
            except ValueError as exc:
                logger.warning("跳过损坏的 badcase 记录 line=%d: %s", line_no, exc)
        return records

    def _write_all_sync(self, records: list[BadcaseRecord]) -> None:
        lines = [_sanitize_badcase(item).model_dump_json() for item in records]
        _atomic_write_lines(self._file_path, lines)

    async def list_badcases(self, status: BadcaseStatus | None = None) -> BadcaseListResponse:
        async with self._lock:
            records = self._read_all_sync()
        records.sort(key=lambda item: item.created_at, reverse=True)
        pending_count = sum(1 for item in records if item.status == BadcaseStatus.PENDING)
        filtered = (
            [item for item in records if item.status == status]
            if status is not None
            else records
        )
        return BadcaseListResponse(
            total=len(filtered),
            pending_count=pending_count,
            items=filtered,
        )

    async def get_badcase(self, badcase_id: str) -> BadcaseRecord | None:
        async with self._lock:
            records = self._read_all_sync()
        for item in records:
            if item.badcase_id == badcase_id:
                return item
        return None

    async def create_badcase(self, record: BadcaseRecord) -> BadcaseRecord:
        enforced = _sanitize_badcase(
            record.model_copy(update={"status": BadcaseStatus.PENDING})
        )
        async with self._lock:
            records = self._read_all_sync()
            records.append(enforced)
            self._write_all_sync(records)
        return enforced

    async def update_badcase(self, record: BadcaseRecord) -> BadcaseRecord:
        sanitized = _sanitize_badcase(record)
        async with self._lock:
            records = self._read_all_sync()
            updated = False
            for idx, existing in enumerate(records):
                if existing.badcase_id == sanitized.badcase_id:
                    records[idx] = sanitized
                    updated = True
                    break
            if not updated:
                records.append(sanitized)
            self._write_all_sync(records)
        return sanitized
