"""全员共享记忆 TEAM_MEMORY.md 文件存储（热读取 + 原子写入 + 长度预警）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import threading

from engine.config import TEAM_MEMORY_WARN_CHARS
from engine.evolution.schemas import TeamMemoryState

logger = logging.getLogger(__name__)

DEFAULT_TEAM_MEMORY_TEMPLATE = """# 团队共享记忆（TEAM_MEMORY）

## 业务术语与表映射
<!-- 按需记录本项目常用业务术语与配置表/字段的映射关系 -->

## 字段与数值口径备注
<!-- 按需记录单位换算、枚举含义与历史版本差异说明 -->

## 全局口径约定
<!-- 按需记录本项目回答边界与权威来源补充说明 -->
"""


class BaseTeamMemoryStore(ABC):
    """TEAM_MEMORY 抽象存储接口。"""

    @abstractmethod
    def load(self) -> TeamMemoryState:
        """热读取最新共享记忆内容与长度预警状态。"""

    @abstractmethod
    def save(self, content: str) -> TeamMemoryState:
        """持久化覆盖保存共享记忆内容。"""

    @abstractmethod
    def append_entry(self, section: str, entry: str) -> TeamMemoryState:
        """向指定二级标题分区追加一条共享记忆条目。"""


class FileTeamMemoryStore(BaseTeamMemoryStore):
    """基于本地 Markdown 文件的热读取团队共享记忆存储。"""

    def __init__(
        self,
        path: Path,
        warn_chars: int = TEAM_MEMORY_WARN_CHARS,
    ) -> None:
        self._path = path
        self._warn_chars = max(200, warn_chars)
        self._lock = threading.Lock()

    def load(self) -> TeamMemoryState:
        """每次调用直接从磁盘热读取，改完立即对所有会话生效。"""
        with self._lock:
            self._ensure_initialized()
            content = self._path.read_text(encoding="utf-8")
            updated_at = datetime.fromtimestamp(self._path.stat().st_mtime, tz=timezone.utc)
        return self._build_state(content, updated_at=updated_at)

    def save(self, content: str) -> TeamMemoryState:
        """原子写入更新后的 TEAM_MEMORY.md 内容并返回最新状态。"""
        normalized = (content or "").replace("\r\n", "\n")
        if normalized and not normalized.endswith("\n"):
            normalized += "\n"
        with self._lock:
            self._atomic_write(normalized)
            updated_at = datetime.fromtimestamp(self._path.stat().st_mtime, tz=timezone.utc)
        return self._build_state(normalized, updated_at=updated_at)

    def append_entry(self, section: str, entry: str) -> TeamMemoryState:
        """将一条记忆追加到目标 `## section` 下（若无该分区则自动创建）。"""
        clean_section = (section or "").strip().lstrip("#").strip() or "全局口径约定"
        clean_entry = (entry or "").strip()
        if not clean_entry:
            return self.load()
        bullet_line = clean_entry if clean_entry.startswith("- ") else f"- {clean_entry}"
        with self._lock:
            self._ensure_initialized()
            existing = self._path.read_text(encoding="utf-8").replace("\r\n", "\n")
            updated = _insert_under_section(existing, clean_section, bullet_line)
            self._atomic_write(updated)
            updated_at = datetime.fromtimestamp(self._path.stat().st_mtime, tz=timezone.utc)
        return self._build_state(updated, updated_at=updated_at)

    def _ensure_initialized(self) -> None:
        if self._path.exists():
            return
        self._atomic_write(DEFAULT_TEAM_MEMORY_TEMPLATE)

    def _atomic_write(self, content: str) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._path.with_suffix(".md.tmp")
        tmp_path.write_text(content, encoding="utf-8")
        os.replace(tmp_path, self._path)

    def _build_state(self, content: str, updated_at: datetime | None) -> TeamMemoryState:
        char_count = len(content)
        over_limit = char_count > self._warn_chars
        warn_message = ""
        if over_limit:
            warn_message = (
                f"TEAM_MEMORY.md 当前共 {char_count} 字符，已超过建议上限 {self._warn_chars} 字符，"
                "建议团队定期精简历史条目，避免上下文过长。"
            )
            logger.warning(
                "team_memory_length_warning path=%s chars=%d limit=%d",
                self._path,
                char_count,
                self._warn_chars,
            )
        return TeamMemoryState(
            content=content,
            char_count=char_count,
            warn_chars=self._warn_chars,
            over_limit=over_limit,
            warn_message=warn_message,
            updated_at=updated_at,
        )


def _insert_under_section(markdown_text: str, section: str, bullet_line: str) -> str:
    """将 bullet_line 插入到匹配的 `## section` 段落末尾。"""
    lines = markdown_text.splitlines()
    target_header = f"## {section}"
    header_idx = next((i for i, ln in enumerate(lines) if ln.strip() == target_header), -1)
    if header_idx < 0:
        suffix = f"\n{target_header}\n{bullet_line}\n"
        return markdown_text.rstrip() + "\n" + suffix if markdown_text.strip() else f"{target_header}\n{bullet_line}\n"

    insert_idx = header_idx + 1
    while insert_idx < len(lines) and not lines[insert_idx].startswith("## "):
        insert_idx += 1
    while insert_idx > header_idx + 1 and not lines[insert_idx - 1].strip():
        insert_idx -= 1
    if bullet_line in {ln.strip() for ln in lines[header_idx + 1 : insert_idx]}:
        return markdown_text
    lines.insert(insert_idx, bullet_line)
    return "\n".join(lines).rstrip() + "\n"
