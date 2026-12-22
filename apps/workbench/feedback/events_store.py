"""防污染隔离反馈池：只追加 var/<project_id>/feedback/feedback_events.jsonl，严禁自动直写线上知识库。"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import shutil
import threading
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from engine.config import ExpectedBehavior, LLMAppSettings
from engine.eval.constants import BADCASE_EVAL_ID_PREFIX, SLOT_STATUS_READY
from engine.exceptions import FeedbackGraduationError, LLMAppError
from engine.schemas import ChatTrace, EvalDatasetItem

logger = logging.getLogger(__name__)
_EVENT_ID_PREFIX = "fbe_"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def detect_auto_capture_triggers(
    trace: ChatTrace,
    *,
    timed_out: bool = False,
) -> list[str]:
    """检测问答轨迹中需自动入待审池的异常信号（引用告警/冲突/DB 离线降级/超时）。"""
    triggers: list[str] = []
    if trace.invalid_citations or trace.out_of_range_citations or trace.ungrounded_numbers:
        triggers.append("citation_warning")
    if trace.doc_db_conflicts:
        triggers.append("db_doc_conflict")
    if trace.db_degraded_reason.strip():
        triggers.append("db_offline_degraded")
    if timed_out:
        triggers.append("timeout")
    return triggers


class FeedbackEventCreateRequest(BaseModel):
    """POST /api/feedback/events 普通用户点踩/点赞提交请求体。"""

    vote: Literal["up", "down"] = "down"
    reason: str = ""
    note: str = ""
    answer: str = ""
    trace: ChatTrace


class FeedbackEventReviewRequest(BaseModel):
    """PATCH /api/admin/feedback/events/{event_id}/review 人工审核记录请求体。"""

    review_status: Literal["reviewed", "dismissed"]
    review_note: str = ""


class FeedbackEventExportEvalRequest(BaseModel):
    """POST /api/admin/feedback/events/{event_id}/export-eval 人工审核后导出至项目评测集。"""

    role: str = "designer"
    category: str = "feedback_regression"
    difficulty: str = "medium"
    question: str = ""
    is_unanswerable: bool = False
    expected_behavior: ExpectedBehavior = ExpectedBehavior.ANSWER
    expected_docs: list[str] = Field(default_factory=list)
    expected_heading_paths: list[str] = Field(default_factory=list)
    must_include_facts: list[str] = Field(default_factory=list)
    reference_answer: str = ""


class FeedbackEventRecord(BaseModel):
    """var/<project_id>/feedback/feedback_events.jsonl 不可变只追加反馈事件记录。"""

    event_id: str
    project_id: str
    release_id: str = ""
    source: Literal["user_manual", "auto_capture"]
    vote: Literal["up", "down", "auto"]
    capture_triggers: list[str] = Field(default_factory=list)
    reason: str = ""
    note: str = ""
    trace_id: str = ""
    question: str = ""
    answer: str = ""
    trace_snapshot: ChatTrace
    review_status: Literal["pending", "reviewed", "exported_eval", "dismissed"] = "pending"
    reviewer: str = ""
    review_note: str = ""
    exported_eval_id: str = ""
    created_at: datetime


class FeedbackReviewAuditEntry(BaseModel):
    """var/<project_id>/feedback/feedback_reviews.jsonl 只追加审核状态变更记录。"""

    event_id: str
    review_status: Literal["reviewed", "exported_eval", "dismissed"]
    reviewer: str = ""
    review_note: str = ""
    exported_eval_id: str = ""
    reviewed_at: datetime


class FeedbackEventListResponse(BaseModel):
    """GET /api/admin/feedback/events 响应。"""

    project_id: str
    total: int
    pending_count: int
    items: list[FeedbackEventRecord] = Field(default_factory=list)


class FeedbackEventsService:
    """物理隔离的只追加反馈与异常自动捕获服务（绝不写入 Golden QA / TEAM_MEMORY）。"""

    def __init__(
        self,
        settings: LLMAppSettings,
        release_id_getter=None,
    ) -> None:
        self._settings = settings
        self._release_id_getter = release_id_getter
        if settings.project_context is not None:
            self._feedback_dir = settings.project_context.runtime_paths.feedback_dir
        else:
            self._feedback_dir = settings.badcases_path.parent / "feedback"
        self._events_path = self._feedback_dir / "feedback_events.jsonl"
        self._reviews_path = self._feedback_dir / "feedback_reviews.jsonl"
        self._lock = threading.Lock()

    def _project_id(self) -> str:
        return self._settings.project_id or "default"

    def _active_release_id(self) -> str:
        if callable(self._release_id_getter):
            return str(self._release_id_getter() or "")
        return ""

    def _append_line(self, path: Path, line: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def _sanitize_trace(self, trace: ChatTrace) -> ChatTrace:
        safe_cfg = dict(trace.model_config_safe)
        for key in list(safe_cfg):
            low = key.lower()
            if any(frag in low for frag in ("api_key", "secret", "password", "token")):
                safe_cfg[key] = ""
        return trace.model_copy(update={"model_config_safe": safe_cfg})

    def record_manual_feedback(self, req: FeedbackEventCreateRequest) -> FeedbackEventRecord:
        """用户手动点赞/点踩入待审池（只追加，绝不自动写入线上知识库）。"""
        safe_trace = self._sanitize_trace(req.trace)
        record = FeedbackEventRecord(
            event_id=f"{_EVENT_ID_PREFIX}{uuid4().hex[:12]}",
            project_id=self._project_id(),
            release_id=self._active_release_id(),
            source="user_manual",
            vote=req.vote,
            capture_triggers=[],
            reason=req.reason.strip(),
            note=req.note.strip(),
            trace_id=safe_trace.request_id,
            question=safe_trace.original_query,
            answer=req.answer,
            trace_snapshot=safe_trace,
            review_status="pending",
            created_at=_utc_now(),
        )
        with self._lock:
            self._append_line(self._events_path, record.model_dump_json())
        return record

    def capture_from_trace(
        self,
        trace: ChatTrace,
        answer: str,
        *,
        timed_out: bool = False,
    ) -> FeedbackEventRecord | None:
        """检测并自动捕获引用告警/冲突/DB 降级/超时等异常现场至隔离待审池。"""
        triggers = detect_auto_capture_triggers(trace, timed_out=timed_out)
        if not triggers:
            return None
        safe_trace = self._sanitize_trace(trace)
        record = FeedbackEventRecord(
            event_id=f"{_EVENT_ID_PREFIX}{uuid4().hex[:12]}",
            project_id=self._project_id(),
            release_id=self._active_release_id(),
            source="auto_capture",
            vote="auto",
            capture_triggers=triggers,
            reason=",".join(triggers),
            note=trace.db_degraded_reason or "",
            trace_id=safe_trace.request_id,
            question=safe_trace.original_query,
            answer=answer,
            trace_snapshot=safe_trace,
            review_status="pending",
            created_at=_utc_now(),
        )
        with self._lock:
            self._append_line(self._events_path, record.model_dump_json())
        logger.info(
            "feedback_auto_captured event_id=%s project_id=%s triggers=%s trace_id=%s",
            record.event_id,
            record.project_id,
            triggers,
            record.trace_id,
        )
        return record

    def _load_merged_events(self) -> list[FeedbackEventRecord]:
        events: list[FeedbackEventRecord] = []
        if self._events_path.exists():
            for line in self._events_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    events.append(FeedbackEventRecord.model_validate_json(line))
        latest_reviews: dict[str, FeedbackReviewAuditEntry] = {}
        if self._reviews_path.exists():
            for line in self._reviews_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    entry = FeedbackReviewAuditEntry.model_validate_json(line)
                    latest_reviews[entry.event_id] = entry
        merged: list[FeedbackEventRecord] = []
        for ev in events:
            rev = latest_reviews.get(ev.event_id)
            if rev is not None:
                ev = ev.model_copy(
                    update={
                        "review_status": rev.review_status,
                        "reviewer": rev.reviewer,
                        "review_note": rev.review_note,
                        "exported_eval_id": rev.exported_eval_id or ev.exported_eval_id,
                    }
                )
            merged.append(ev)
        merged.sort(key=lambda item: item.created_at, reverse=True)
        return merged

    def list_events(self, status: str = "", source: str = "") -> FeedbackEventListResponse:
        """列出隔离待审池事件（合并最新审核状态）。"""
        with self._lock:
            all_items = self._load_merged_events()
        pending_count = sum(1 for item in all_items if item.review_status == "pending")
        filtered = all_items
        if status.strip():
            filtered = [item for item in filtered if item.review_status == status.strip()]
        if source.strip():
            filtered = [item for item in filtered if item.source == source.strip()]
        return FeedbackEventListResponse(
            project_id=self._project_id(),
            total=len(filtered),
            pending_count=pending_count,
            items=filtered,
        )

    def _require_event(self, event_id: str) -> FeedbackEventRecord:
        for item in self._load_merged_events():
            if item.event_id == event_id:
                return item
        raise LLMAppError(f"反馈事件不存在: {event_id}", code="feedback_event_not_found", status_code=404)

    def review_event(
        self,
        event_id: str,
        req: FeedbackEventReviewRequest,
        reviewer: str = "",
    ) -> FeedbackEventRecord:
        """记录人工审核结论（只追加审核日志，不修改原始事件行）。"""
        with self._lock:
            ev = self._require_event(event_id)
            entry = FeedbackReviewAuditEntry(
                event_id=event_id,
                review_status=req.review_status,
                reviewer=reviewer,
                review_note=req.review_note.strip(),
                reviewed_at=_utc_now(),
            )
            self._append_line(self._reviews_path, entry.model_dump_json())
            return ev.model_copy(
                update={
                    "review_status": entry.review_status,
                    "reviewer": entry.reviewer,
                    "review_note": entry.review_note,
                }
            )

    def _append_eval_item_file(
        self,
        question: str,
        facts: list[str],
        req: FeedbackEventExportEvalRequest,
    ) -> str:
        eval_path = self._settings.eval_dataset_path
        backup_path = self._settings.eval_dataset_backup_path
        existing_lines: list[str] = []
        seen_ids: set[str] = set()
        if eval_path.exists():
            for raw in eval_path.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line:
                    continue
                existing_lines.append(line)
                parsed = json.loads(line)
                if parsed.get("id"):
                    seen_ids.add(str(parsed["id"]))
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(eval_path, backup_path)

        idx = 1
        while f"{BADCASE_EVAL_ID_PREFIX}{idx:03d}" in seen_ids:
            idx += 1
        new_id = f"{BADCASE_EVAL_ID_PREFIX}{idx:03d}"
        item = EvalDatasetItem(
            id=new_id,
            slot_status=SLOT_STATUS_READY,
            replace_guide="",
            role=req.role.strip() or "designer",
            category=req.category.strip() or "feedback_regression",
            difficulty=req.difficulty.strip() or "medium",
            question=question,
            is_unanswerable=req.is_unanswerable,
            expected_behavior=req.expected_behavior,
            expected_docs=list(req.expected_docs),
            expected_heading_paths=list(req.expected_heading_paths),
            must_include_facts=facts,
            reference_answer=req.reference_answer.strip(),
            eval_retrieval=not (req.is_unanswerable and not req.expected_docs),
            eval_llm=True,
        )
        eval_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = eval_path.with_name(f"{eval_path.name}.{uuid4().hex[:8]}.tmp")
        tmp.write_text("\n".join([*existing_lines, item.model_dump_json()]) + "\n", encoding="utf-8")
        os.replace(tmp, eval_path)
        return new_id

    def export_event_to_eval(
        self,
        event_id: str,
        req: FeedbackEventExportEvalRequest,
        reviewer: str = "",
    ) -> FeedbackEventRecord:
        """研发人工审核后，将单条待审反馈导出沉淀至本项目评测集。"""
        with self._lock:
            ev = self._require_event(event_id)
            question = req.question.strip() or ev.question.strip()
            if not question:
                raise FeedbackGraduationError("question 不能为空")
            facts = [f.strip() for f in req.must_include_facts if f.strip()]
            if not facts and req.reference_answer.strip():
                facts = [req.reference_answer.strip()]
            if not facts:
                raise FeedbackGraduationError("must_include_facts 或 reference_answer 至少填写一项")

            new_id = self._append_eval_item_file(question, facts, req)
            entry = FeedbackReviewAuditEntry(
                event_id=event_id,
                review_status="exported_eval",
                reviewer=reviewer,
                review_note=f"exported_to_eval:{new_id}",
                exported_eval_id=new_id,
                reviewed_at=_utc_now(),
            )
            self._append_line(self._reviews_path, entry.model_dump_json())
            return ev.model_copy(
                update={
                    "review_status": "exported_eval",
                    "reviewer": reviewer,
                    "review_note": entry.review_note,
                    "exported_eval_id": new_id,
                }
            )
