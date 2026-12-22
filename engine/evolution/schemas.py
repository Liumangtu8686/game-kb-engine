"""文件化团队共享进化闭环强类型契约（TEAM_MEMORY / SQL_EXAMPLES / knowledge_gaps）。"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from engine.config import TEAM_MEMORY_WARN_CHARS

KnowledgeGapTrigger = Literal[
    "thumbs_down",
    "low_retrieval_score",
    "ungrounded_numbers",
    "db_query_failed",
]
KnowledgeGapStatus = Literal["open", "resolved"]


class TeamMemoryState(BaseModel):
    """TEAM_MEMORY.md 读取/保存状态与长度告警提示。"""

    content: str = ""
    char_count: int = 0
    warn_chars: int = TEAM_MEMORY_WARN_CHARS
    over_limit: bool = False
    warn_message: str = ""
    updated_at: datetime | None = None


class TeamMemoryUpdateRequest(BaseModel):
    """保存全量 TEAM_MEMORY.md 请求体。"""

    content: str = ""


class TeamMemoryAppendRequest(BaseModel):
    """向 TEAM_MEMORY.md 指定分区追加一条共享记忆（可选联动标记盲区已解决）。"""

    section: str = Field(min_length=1)
    entry: str = Field(min_length=1)
    resolve_gap_id: str = ""


class SQLExampleRecord(BaseModel):
    """SQL_EXAMPLES.yaml 单条收藏查库范例。"""

    id: str
    question: str
    tables: list[str] = Field(default_factory=list)
    sql: str
    note: str = ""
    created_at: datetime


class SQLExampleCreateRequest(BaseModel):
    """收藏为查库范例请求体。"""

    question: str = Field(min_length=1)
    tables: list[str] = Field(default_factory=list)
    sql: str = Field(min_length=1)
    note: str = ""


class SQLExampleListResponse(BaseModel):
    """GET /api/evolution/sql-examples 响应。"""

    total: int
    items: list[SQLExampleRecord] = Field(default_factory=list)


class KnowledgeGapRecord(BaseModel):
    """knowledge_gaps.jsonl 单条知识盲区/故障记录。"""

    gap_id: str
    question: str
    trigger: KnowledgeGapTrigger
    reason: str = ""
    answer_preview: str = ""
    request_id: str = ""
    mode: str = ""
    intent: str = ""
    top1_score: float = 0.0
    status: KnowledgeGapStatus = "open"
    resolved_note: str = ""
    created_at: datetime
    updated_at: datetime


class KnowledgeGapCreateRequest(BaseModel):
    """手动或自动新增盲区记录请求体。"""

    question: str = Field(min_length=1)
    trigger: KnowledgeGapTrigger
    reason: str = ""
    answer_preview: str = ""
    request_id: str = ""
    mode: str = ""
    intent: str = ""
    top1_score: float = 0.0


class KnowledgeGapResolveRequest(BaseModel):
    """标记盲区已解决请求体。"""

    resolved_note: str = ""


class KnowledgeGapListResponse(BaseModel):
    """GET /api/evolution/gaps 响应。"""

    total: int
    open_count: int
    items: list[KnowledgeGapRecord] = Field(default_factory=list)


class QuickFeedbackRequest(BaseModel):
    """前端问答卡片 👍 / 👎 轻量反馈请求体。"""

    vote: Literal["up", "down"]
    question: str = Field(min_length=1)
    answer: str = ""
    reason: str = ""
    request_id: str = ""
    mode: str = ""
    intent: str = ""
    top1_score: float = 0.0


class QuickFeedbackResponse(BaseModel):
    """轻量反馈响应体。"""

    ok: bool = True
    vote: Literal["up", "down"]
    gap_id: str = ""
