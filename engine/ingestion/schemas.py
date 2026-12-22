"""ingestion Pydantic v2 强类型数据契约与状态枚举。"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class DocumentStatus(str, Enum):
    """文档生命周期状态。"""

    ACTIVE = "active"
    DRAFT = "draft"
    DEPRECATED = "deprecated"


class IngestionRunStatus(str, Enum):
    """入库同步执行状态。"""

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    QA_FAILED = "qa_failed"
    ROLLED_BACK = "rolled_back"
    DRY_RUN = "dry_run"
    SKIPPED = "skipped"


class DraftStatus(str, Enum):
    """草稿审核流转状态（5 态 + 驳回 + 归档删除）。"""

    UPLOADED = "uploaded"
    SCRIPT_CLEANED = "script_cleaned"
    AGENT_REVIEWED = "agent_reviewed"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    INDEXED = "indexed"
    REJECTED = "rejected"
    PENDING_DELETE = "pending_delete"
    ARCHIVED = "archived"


class DraftRiskLevel(str, Enum):
    """草稿风险等级。"""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class AnnotationStatus(str, Enum):
    """切块业务标注状态。"""

    ACTIVE = "active"
    NEEDS_RECONFIRM = "needs_reconfirm"


class QASeverity(str, Enum):
    """质检问题严重级别。"""

    ERROR = "error"
    WARNING = "warning"


class QARule(str, Enum):
    """质检规则枚举。"""

    EMPTY_DOCUMENT = "empty_document"
    EMPTY_CHUNK = "empty_chunk"
    GARBLED_ENCODING = "garbled_encoding"
    CONTROL_CHAR = "control_char"
    MISSING_H1 = "missing_h1"
    SKIPPED_HEADING_LEVEL = "skipped_heading_level"
    EMPTY_SECTION = "empty_section"
    BROKEN_INTERNAL_LINK = "broken_internal_link"
    BROKEN_ANCHOR_LINK = "broken_anchor_link"
    UNCLOSED_CODE_FENCE = "unclosed_code_fence"
    UNCLOSED_MARKER = "unclosed_marker"
    OVERSIZED_CHUNK = "oversized_chunk"
    DANGLING_PARENT_REF = "dangling_parent_ref"


class QAIssue(BaseModel):
    """单条可定位质检问题。"""

    doc_id: str
    rel_path: str
    line: int = Field(ge=1)
    rule: QARule
    severity: QASeverity
    detail: str


class IngestionQAReport(BaseModel):
    """入库质检门禁总报告。"""

    passed: bool
    total_docs: int = 0
    error_count: int = 0
    warning_count: int = 0
    issues: list[QAIssue] = Field(default_factory=list)


class SourceDocument(BaseModel):
    """从磁盘或夹具读取的源 Markdown 文档。"""

    doc_id: str
    rel_path: str
    raw_text: str
    doc_hash: str
    encoding_errors: list[str] = Field(default_factory=list)


class DocumentRecord(BaseModel):
    """documents 表持久化解构记录。"""

    doc_id: str
    rel_path: str
    doc_hash: str
    status: DocumentStatus = DocumentStatus.ACTIVE
    version: str = ""
    system_module: str = ""
    frontmatter: dict[str, Any] = Field(default_factory=dict)
    uncaptioned_image_count: int = 0
    updated_at: datetime | None = None


class ParentChunkRecord(BaseModel):
    """parent_chunks 表持久化解构记录（level 0 / 2 / 3）。"""

    parent_id: str
    doc_id: str
    level: int
    heading_path: str
    content: str
    char_len: int
    content_hash: str
    version: str = ""
    is_ignored: bool = False
    extra_meta: dict[str, Any] = Field(default_factory=dict)


class ChildChunkRecord(BaseModel):
    """待写入向量库的子块记录。"""

    child_id: str
    parent_id: str
    doc_id: str
    chunk_index: int
    heading_path: str
    content: str
    char_len: int
    content_hash: str
    version: str = ""
    chapter_id: str = ""
    section_ids: list[str] = Field(default_factory=list)
    search_text: str = ""
    is_ignored: bool = False
    uncaptioned_image_count: int = 0


class ChunkMappingRecord(BaseModel):
    """chunk_mappings 表持久化映射记录。"""

    child_id: str
    parent_id: str
    doc_id: str
    chunk_index: int
    content_hash: str
    version: str = ""
    extra_meta: dict[str, Any] = Field(default_factory=dict)


class ParsedDocumentBundle(BaseModel):
    """单篇文档切分后的完整产物束。"""

    document: DocumentRecord
    parents: list[ParentChunkRecord] = Field(default_factory=list)
    children: list[ChildChunkRecord] = Field(default_factory=list)
    mappings: list[ChunkMappingRecord] = Field(default_factory=list)


class ExistingDocState(BaseModel):
    """库内已同步文档的轻量指纹状态。"""

    doc_id: str
    rel_path: str = ""
    doc_hash: str
    status: DocumentStatus = DocumentStatus.ACTIVE
    version: str = ""
    parent_hashes: dict[str, str] = Field(default_factory=dict)
    child_hashes: dict[str, str] = Field(default_factory=dict)


class DocumentDiff(BaseModel):
    """增量变更感知 Diff 结果。"""

    added: list[str] = Field(default_factory=list)
    modified: list[str] = Field(default_factory=list)
    deleted: list[str] = Field(default_factory=list)
    unchanged: list[str] = Field(default_factory=list)


class GoldenQAStaleSnapshot(BaseModel):
    """事务回滚用 golden_qa 变更前快照。"""

    qa_id: str
    is_stale: bool
    status: str
    stale_reason: str
    version: int


class TransactionSnapshot(BaseModel):
    """事务提交前快照，用于向量写入失败时的补偿回滚。"""

    run_id: str
    stale_qa_count: int = 0
    previous_bundles: list[ParsedDocumentBundle] = Field(default_factory=list)
    previous_golden_qa: list[GoldenQAStaleSnapshot] = Field(default_factory=list)


class IngestionRunRecord(BaseModel):
    """ingestion_runs 表审计记录。"""

    run_id: str
    status: IngestionRunStatus
    docs_added: int = 0
    docs_updated: int = 0
    docs_deleted: int = 0
    qa_report: IngestionQAReport = Field(default_factory=lambda: IngestionQAReport(passed=True))
    skipped_docs: list[dict[str, Any]] = Field(default_factory=list)
    error_message: str = ""
    started_at: datetime
    finished_at: datetime | None = None


class SyncSummary(BaseModel):
    """增量同步对外汇总报告。"""

    run_id: str
    status: IngestionRunStatus
    index_namespace: str = "prod"
    dry_run: bool = False
    qa_only: bool = False
    diff: DocumentDiff
    qa_report: IngestionQAReport
    total_docs: int = 0
    total_parents: int = 0
    total_children: int = 0
    stale_qa_marked: int = 0
    skipped_docs: list[dict[str, Any]] = Field(default_factory=list)
    duration_ms: int = 0
    error_message: str = ""


class ImagePatch(BaseModel):
    """受限审核 Agent 输出的结构化图片图注补丁。"""

    image: str
    alt: str
    caption: str
    is_ui_screenshot: bool = True
    used_fallback: bool = False


class AgentAuditReport(BaseModel):
    """受限审核 Agent 只读语义巡检报告。"""

    heading_fixes: list[dict[str, Any]] = Field(default_factory=list)
    placeholders: list[str] = Field(default_factory=list)
    numeric_risks: list[str] = Field(default_factory=list)
    chunk_split_risks: list[str] = Field(default_factory=list)
    naming_inconsistencies: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ReviewAgentResult(BaseModel):
    """受限审核 Agent 完整输出。"""

    image_patches: list[ImagePatch] = Field(default_factory=list)
    audit_report: AgentAuditReport = Field(default_factory=AgentAuditReport)
    patched_markdown: str
    uncaptioned_image_count: int = 0
    warnings: list[str] = Field(default_factory=list)


class ChunkAnnotationRecord(BaseModel):
    """chunk_annotations 表内容哈希锚定业务标注。"""

    annotation_id: str
    doc_id: str
    heading_path: str
    content_hash: str
    aliases: list[str] = Field(default_factory=list)
    linked_db_tables: list[str] = Field(default_factory=list)
    is_ignored: bool = False
    custom_notes: str = ""
    status: AnnotationStatus = AnnotationStatus.ACTIVE
    updated_at: datetime | None = None


class AnnotationInheritanceResult(BaseModel):
    """内容哈希标注继承结果汇总。"""

    inherited_count: int = 0
    reconfirm_count: int = 0
    active_annotations: list[ChunkAnnotationRecord] = Field(default_factory=list)


class IngestionDraftRecord(BaseModel):
    """ingestion_drafts 表草稿实体。"""

    draft_id: str
    doc_id: str
    source_filename: str
    staging_dir: str
    status: DraftStatus
    risk_level: DraftRiskLevel = DraftRiskLevel.MEDIUM
    qa_report: dict[str, Any] = Field(default_factory=dict)
    agent_audit_report: dict[str, Any] = Field(default_factory=dict)
    image_patches: list[dict[str, Any]] = Field(default_factory=list)
    chunk_preview_summary: dict[str, Any] = Field(default_factory=dict)
    doc_metadata: dict[str, Any] = Field(default_factory=dict)
    error_message: str = ""
    created_at: datetime | None = None
    updated_at: datetime | None = None
