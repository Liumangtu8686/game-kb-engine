"""跨游戏标准证据信封模型（用于多源冲突核对、溯源审计与标准 MCP 契约对齐）。"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class EvidenceRecord(BaseModel):
    """单条结构化证据记录（实体/属性/原始值与单位/归一化值/版本/环境/来源）。"""

    model_config = ConfigDict(frozen=True)

    source_type: Literal["db", "doc", "golden_qa"]
    source_ref: str
    source_index: int
    entity_key: str = ""
    entity_aliases: tuple[str, ...] = ()
    table_or_doc: str = ""
    attribute: str
    column_name: str = ""
    raw_value: Any
    raw_unit: str = ""
    display_text: str = ""
    canonical_value: float | str | None = None
    canonical_unit: str = ""
    version: str = ""
    environment: str = ""
    unavailable_reason: str = ""
