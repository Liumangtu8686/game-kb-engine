"""文档清洗与切块审核工作台 Pydantic v2 强类型契约。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from engine.config import (
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_INDEX_NAMESPACE,
    DEFAULT_VECTOR_BACKEND,
    AnnotationStatus,
    DraftStatus,
    RiskLevel,
)


class ImagePatchItem(BaseModel):
    """单张配图的 Agent 视觉图注与人工修订条目。"""

    image: str
    alt: str = ""
    caption: str = ""
    uncaptioned: bool = False
    asset_url: str = ""


class ChunkAnnotationInput(BaseModel):
    """前端提交的父切块业务标注。"""

    heading_path: str = Field(min_length=1)
    content_hash: str = ""
    aliases: list[str] = Field(default_factory=list)
    linked_db_tables: list[str] = Field(default_factory=list)
    is_ignored: bool = False
    custom_notes: str = ""


class ChunkAnnotationRecord(ChunkAnnotationInput):
    """带哈希锚定与继承状态的切块标注记录。"""

    annotation_id: str = ""
    doc_id: str = ""
    status: AnnotationStatus = AnnotationStatus.ACTIVE
    updated_at: datetime | None = None
    inheritance_state: Literal["new", "inherited_active", "needs_reconfirm"] = "new"


class ChildChunkPreview(BaseModel):
    """内存预览子切片结构。"""

    child_id: str
    chunk_index: int
    heading_path: str
    content: str
    char_len: int
    content_hash: str
    is_ignored: bool = False


class ParentChunkPreview(BaseModel):
    """内存预览父切块结构（含子节点与业务标注）。"""

    parent_id: str
    level: int
    heading_path: str
    content: str
    char_len: int
    content_hash: str
    is_ignored: bool = False
    has_split_directive: bool = False
    has_merge_next_directive: bool = False
    children: list[ChildChunkPreview] = Field(default_factory=list)
    annotation: ChunkAnnotationRecord | None = None


class ChunkTreePreview(BaseModel):
    """单篇文档实时切块树预览结果。"""

    doc_id: str
    frontmatter: dict[str, Any] = Field(default_factory=dict)
    parent_count: int = 0
    child_count: int = 0
    ignored_parent_count: int = 0
    uncaptioned_image_count: int = 0
    effective_markdown: str = ""
    parents: list[ParentChunkPreview] = Field(default_factory=list)


class DraftSummary(BaseModel):
    """ingestion_drafts 列表摘要契约。"""

    draft_id: str
    doc_id: str
    source_filename: str
    staging_dir: str
    status: DraftStatus = DraftStatus.UPLOADED
    risk_level: RiskLevel = RiskLevel.MEDIUM
    qa_report: dict[str, Any] = Field(default_factory=dict)
    agent_audit_report: dict[str, Any] = Field(default_factory=dict)
    image_patches: list[ImagePatchItem] = Field(default_factory=list)
    chunk_preview_summary: dict[str, Any] = Field(default_factory=dict)
    doc_metadata: dict[str, Any] = Field(default_factory=dict)
    error_message: str = ""
    created_at: datetime
    updated_at: datetime


class DraftDetail(DraftSummary):
    """草稿详情契约（附带 Markdown 原文、图片路径与切块树预览）。"""

    markdown_content: str = ""
    frontmatter: dict[str, Any] = Field(default_factory=dict)
    asset_paths: list[str] = Field(default_factory=list)
    chunk_tree: ChunkTreePreview | None = None


class DraftListResponse(BaseModel):
    """GET /api/ingestion/drafts 响应。"""

    total: int
    items: list[DraftSummary] = Field(default_factory=list)


class DraftUploadResponse(BaseModel):
    """POST /api/ingestion/drafts/upload 响应。"""

    draft: DraftSummary


class PreviewChunksRequest(BaseModel):
    """POST /api/ingestion/drafts/{draft_id}/preview-chunks 请求体。"""

    markdown_content: str | None = None
    image_patches: list[ImagePatchItem] = Field(default_factory=list)
    doc_metadata: dict[str, Any] = Field(default_factory=dict)
    annotations: list[ChunkAnnotationInput] = Field(default_factory=list)
    directives_by_heading: dict[str, list[str]] = Field(default_factory=dict)


class ApproveDraftRequest(BaseModel):
    """POST /api/ingestion/drafts/{draft_id}/approve 请求体。"""

    markdown_content: str | None = None
    image_patches: list[ImagePatchItem] = Field(default_factory=list)
    system_module: str = ""
    version: str = ""
    doc_status: str = "active"
    doc_metadata: dict[str, Any] = Field(default_factory=dict)
    annotations: list[ChunkAnnotationInput] = Field(default_factory=list)


class RejectDraftRequest(BaseModel):
    """POST /api/ingestion/drafts/{draft_id}/reject 请求体。"""

    reason: str = ""


class OnlineDocSummary(BaseModel):
    """线上已入库文档摘要。"""

    doc_id: str
    rel_path: str = ""
    doc_hash: str = ""
    status: str = "active"
    version: str = ""
    system_module: str = ""
    parent_count: int = 0
    child_count: int = 0
    uncaptioned_image_count: int = 0
    updated_at: datetime | None = None


class OnlineDocListResponse(BaseModel):
    """GET /api/ingestion/docs 响应。"""

    total: int
    items: list[OnlineDocSummary] = Field(default_factory=list)


class DeleteDocResponse(BaseModel):
    """DELETE /api/ingestion/docs/{doc_id} 响应。"""

    doc_id: str
    draft_id: str
    status: str
    archived_path: str = ""
    message: str = ""


class IngestionRunItem(BaseModel):
    """ingestion_runs 同步批次日志条目。"""

    run_id: str
    status: str
    docs_added: int = 0
    docs_updated: int = 0
    docs_deleted: int = 0
    qa_report_json: dict[str, Any] = Field(default_factory=dict)
    error_message: str = ""
    started_at: datetime | None = None
    finished_at: datetime | None = None


class IngestionRunListResponse(BaseModel):
    """GET /api/ingestion/runs 响应。"""

    total: int
    items: list[IngestionRunItem] = Field(default_factory=list)


class TriggerScanResponse(BaseModel):
    """POST /api/ingestion/trigger 响应。"""

    triggered: bool = True
    trigger_file: str = ""
    message: str = ""


class KBStateSummary(BaseModel):
    """知识库检索后端与单调 revision 状态。"""

    vector_backend: str = DEFAULT_VECTOR_BACKEND
    index_namespace: str = DEFAULT_INDEX_NAMESPACE
    revision: int = 0
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    doc_count: int = 0
    chunk_count: int = 0
    retrieval_online: bool = False
