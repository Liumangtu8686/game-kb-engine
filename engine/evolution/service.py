"""文件化团队共享进化闭环门面服务（TEAM_MEMORY / SQL_EXAMPLES / knowledge_gaps）。"""
from __future__ import annotations

import logging

from engine.config import LLMAppSettings
from engine.evolution.gap_store import BaseKnowledgeGapStore
from engine.evolution.schemas import (
    KnowledgeGapCreateRequest,
    KnowledgeGapListResponse,
    KnowledgeGapRecord,
    KnowledgeGapTrigger,
    QuickFeedbackRequest,
    QuickFeedbackResponse,
    SQLExampleCreateRequest,
    SQLExampleListResponse,
    SQLExampleRecord,
    TeamMemoryAppendRequest,
    TeamMemoryState,
)
from engine.evolution.sql_examples import BaseSQLExampleStore, YamlSQLExampleStore
from engine.evolution.team_memory import BaseTeamMemoryStore
from engine.exceptions import LLMAppError
from engine.schemas import SQLExampleHitRef

logger = logging.getLogger(__name__)


class EvolutionService:
    """统一编排共享记忆热加载、查库范例收藏/召回与盲区自动收集。"""

    def __init__(
        self,
        team_memory_store: BaseTeamMemoryStore,
        sql_example_store: BaseSQLExampleStore,
        gap_store: BaseKnowledgeGapStore,
        settings: LLMAppSettings,
    ) -> None:
        self._memory = team_memory_store
        self._sql_examples = sql_example_store
        self._gaps = gap_store
        self._settings = settings

    @property
    def team_memory_store(self) -> BaseTeamMemoryStore:
        return self._memory

    @property
    def sql_example_store(self) -> BaseSQLExampleStore:
        return self._sql_examples

    async def close(self) -> None:
        if isinstance(self._sql_examples, YamlSQLExampleStore):
            await self._sql_examples.close()

    def get_team_memory(self) -> TeamMemoryState:
        return self._memory.load()

    def save_team_memory(self, content: str) -> TeamMemoryState:
        state = self._memory.save(content)
        logger.info("team_memory_saved chars=%d over_limit=%s", state.char_count, state.over_limit)
        return state

    def append_team_memory(self, req: TeamMemoryAppendRequest) -> TeamMemoryState:
        state = self._memory.append_entry(req.section, req.entry)
        if req.resolve_gap_id.strip():
            self._gaps.resolve_gap(
                req.resolve_gap_id.strip(),
                resolved_note=f"已补充至 TEAM_MEMORY ({req.section}): {req.entry.strip()[:80]}",
            )
        logger.info(
            "team_memory_appended section=%s chars=%d gap_id=%s",
            req.section,
            state.char_count,
            req.resolve_gap_id or "-",
        )
        return state

    def list_sql_examples(self) -> SQLExampleListResponse:
        items = self._sql_examples.list_examples()
        return SQLExampleListResponse(total=len(items), items=items)

    def create_sql_example(self, req: SQLExampleCreateRequest) -> SQLExampleRecord:
        record = self._sql_examples.add_example(req)
        logger.info("sql_example_created id=%s tables=%s", record.id, record.tables)
        return record

    def delete_sql_example(self, example_id: str) -> dict[str, str | bool]:
        deleted = self._sql_examples.delete_example(example_id)
        if not deleted:
            raise LLMAppError(f"查库范例 {example_id} 不存在", code="sql_example_not_found", status_code=404)
        logger.info("sql_example_deleted id=%s", example_id)
        return {"deleted": True, "id": example_id}

    async def retrieve_sql_examples(self, query: str) -> list[SQLExampleHitRef]:
        return await self._sql_examples.retrieve(
            query,
            top_k=self._settings.sql_example_top_k,
            min_score=self._settings.sql_example_min_score,
        )

    def list_gaps(self, status: str = "") -> KnowledgeGapListResponse:
        items, total, open_count = self._gaps.list_gaps(status=status)
        return KnowledgeGapListResponse(total=total, open_count=open_count, items=items)

    def create_gap(self, req: KnowledgeGapCreateRequest) -> KnowledgeGapRecord:
        return self._gaps.append_gap(req)

    def resolve_gap(self, gap_id: str, resolved_note: str = "") -> KnowledgeGapRecord:
        rec = self._gaps.resolve_gap(gap_id, resolved_note=resolved_note)
        logger.info("knowledge_gap_resolved gap_id=%s", gap_id)
        return rec

    def record_auto_gap(
        self,
        question: str,
        trigger: KnowledgeGapTrigger,
        reason: str,
        answer_preview: str = "",
        request_id: str = "",
        mode: str = "",
        intent: str = "",
        top1_score: float = 0.0,
    ) -> KnowledgeGapRecord:
        rec = self._gaps.append_gap(
            KnowledgeGapCreateRequest(
                question=question,
                trigger=trigger,
                reason=reason,
                answer_preview=answer_preview,
                request_id=request_id,
                mode=mode,
                intent=intent,
                top1_score=top1_score,
            )
        )
        logger.info(
            "knowledge_gap_recorded gap_id=%s trigger=%s request_id=%s",
            rec.gap_id,
            trigger,
            request_id or "-",
        )
        return rec

    def submit_feedback(self, req: QuickFeedbackRequest) -> QuickFeedbackResponse:
        if req.vote == "up":
            logger.info("chat_feedback_up request_id=%s", req.request_id or "-")
            return QuickFeedbackResponse(ok=True, vote="up", gap_id="")
        rec = self.record_auto_gap(
            question=req.question,
            trigger="thumbs_down",
            reason=req.reason.strip() or "用户点踩反馈回答不准确或未覆盖需求",
            answer_preview=req.answer,
            request_id=req.request_id,
            mode=req.mode,
            intent=req.intent,
            top1_score=req.top1_score,
        )
        return QuickFeedbackResponse(ok=True, vote="down", gap_id=rec.gap_id)
