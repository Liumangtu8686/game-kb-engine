"""文档清洗与切块审核工作台核心服务（零跨包导入 ingestion / rag_core）。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any
import uuid

import httpx

from engine.config import (
    ARCHIVE_DIR_NAME,
    DEFAULT_RUNS_LIMIT,
    DRAFT_ID_HEX_LEN,
    DRAFT_ID_PREFIX,
    MAX_UPLOAD_BYTES,
    STAGING_DIR_NAME,
    TRIGGER_SCAN_FILENAME,
    AnnotationStatus,
    DraftStatus,
    LLMAppSettings,
    RiskLevel,
)
from engine.exceptions import DraftNotFoundError, DraftStateError, DraftValidationError
from apps.workbench.ingestion_workbench.pg_draft_store import (
    BaseDraftWorkbenchStore,
    resolve_annotation_inheritance,
)
from apps.workbench.ingestion_workbench.preview_chunker import (
    apply_heading_directives,
    apply_image_patches_to_markdown,
    extract_frontmatter,
    extract_image_patches_from_markdown,
    preview_chunk_markdown,
    upsert_frontmatter,
)
from apps.workbench.ingestion_workbench.schemas import (
    ApproveDraftRequest,
    ChunkAnnotationInput,
    ChunkAnnotationRecord,
    ChunkTreePreview,
    DeleteDocResponse,
    DraftDetail,
    DraftListResponse,
    DraftSummary,
    DraftUploadResponse,
    ImagePatchItem,
    IngestionRunListResponse,
    KBStateSummary,
    OnlineDocListResponse,
    PreviewChunksRequest,
    RejectDraftRequest,
    TriggerScanResponse,
)
from apps.workbench.ingestion_workbench.staging_fs import (
    archive_online_doc_files,
    atomic_write_text,
    cleanup_staging_dir,
    find_staging_markdown,
    list_staging_assets,
    resolve_safe_asset_path,
    resolve_staging_dir,
    sanitize_upload_filename,
    validate_doc_id,
    write_upload_to_staging,
)

logger = logging.getLogger(__name__)
_HEALTH_PROBE_TIMEOUT_SEC = 2.0


def _enrich_image_urls(patches: list[ImagePatchItem], draft_id: str) -> list[ImagePatchItem]:
    enriched: list[ImagePatchItem] = []
    for item in patches:
        clean_rel = item.image.lstrip("./")
        url = item.asset_url or f"/api/ingestion/drafts/{draft_id}/assets/{clean_rel}"
        enriched.append(item.model_copy(update={"asset_url": url}))
    return enriched


def _apply_annotations_to_tree(
    tree: ChunkTreePreview,
    stored_annotations: list[ChunkAnnotationRecord],
    draft_overrides: list[ChunkAnnotationInput] | None = None,
) -> ChunkTreePreview:
    override_map = {item.heading_path: item for item in (draft_overrides or [])}
    updated_parents = []
    for parent in tree.parents:
        override = override_map.get(parent.heading_path)
        if override is not None:
            ann = ChunkAnnotationRecord(
                doc_id=tree.doc_id,
                heading_path=parent.heading_path,
                content_hash=parent.content_hash,
                aliases=list(override.aliases),
                linked_db_tables=list(override.linked_db_tables),
                is_ignored=override.is_ignored,
                custom_notes=override.custom_notes,
                status=AnnotationStatus.ACTIVE,
                inheritance_state="new",
            )
            updated_parents.append(parent.model_copy(update={"annotation": ann, "is_ignored": parent.is_ignored or override.is_ignored}))
            continue
        inherited = resolve_annotation_inheritance(
            doc_id=tree.doc_id,
            heading_path=parent.heading_path,
            content_hash=parent.content_hash,
            stored_records=stored_annotations,
        )
        updated_parents.append(
            parent.model_copy(
                update={
                    "annotation": inherited,
                    "is_ignored": parent.is_ignored or (bool(inherited.is_ignored) if inherited else False),
                }
            )
        )
    ignored_count = sum(1 for p in updated_parents if p.is_ignored)
    return tree.model_copy(update={"parents": updated_parents, "ignored_parent_count": ignored_count})


class IngestionWorkbenchService:
    """文档上传暂存、实时预览切块、人工批准/驳回及线上文档运维服务。"""

    def __init__(
        self,
        store: BaseDraftWorkbenchStore,
        http_client: httpx.AsyncClient,
        settings: LLMAppSettings,
    ) -> None:
        self._store = store
        self._http = http_client
        self._settings = settings

    @property
    def _data_root(self) -> Path:
        return self._settings.ingestion_data_dir

    @property
    def _staging_root(self) -> Path:
        return self._data_root / STAGING_DIR_NAME

    @property
    def _archive_root(self) -> Path:
        return self._data_root / ARCHIVE_DIR_NAME

    async def _require_draft(self, draft_id: str) -> DraftSummary:
        draft = await self._store.get_draft(draft_id)
        if draft is None:
            raise DraftNotFoundError(draft_id)
        return draft

    async def upload_draft(self, filename: str, content_bytes: bytes) -> DraftUploadResponse:
        """接收 .docx / .md / .zip 上传并暂存至 data/.staging/<draft_id>/。"""
        clean_name = sanitize_upload_filename(filename)
        if not content_bytes:
            raise DraftValidationError("上传文件内容为空")
        if len(content_bytes) > MAX_UPLOAD_BYTES:
            raise DraftValidationError("上传文件超出最大限制 (50MB)")

        draft_id = f"{DRAFT_ID_PREFIX}{uuid.uuid4().hex[:DRAFT_ID_HEX_LEN]}"
        staging_dir = self._staging_root / draft_id
        doc_id, md_path = await asyncio.to_thread(write_upload_to_staging, clean_name, content_bytes, staging_dir)

        patches, frontmatter, summary = await self._extract_initial_md_meta(draft_id, doc_id, md_path)
        now = datetime.now(timezone.utc)
        draft = DraftSummary(
            draft_id=draft_id,
            doc_id=doc_id,
            source_filename=clean_name,
            staging_dir=str(staging_dir),
            status=DraftStatus.UPLOADED,
            risk_level=RiskLevel.MEDIUM,
            image_patches=patches,
            chunk_preview_summary=summary,
            doc_metadata=frontmatter,
            created_at=now,
            updated_at=now,
        )
        created = await self._store.create_draft(draft)
        logger.info("upload_draft draft_id=%s doc_id=%s file=%s", draft_id, doc_id, clean_name)
        return DraftUploadResponse(draft=created)

    async def _extract_initial_md_meta(
        self,
        draft_id: str,
        doc_id: str,
        md_path: Path | None,
    ) -> tuple[list[ImagePatchItem], dict[str, Any], dict[str, Any]]:
        if md_path is None or not md_path.exists():
            return [], {}, {}
        raw_md = await asyncio.to_thread(md_path.read_text, "utf-8")
        frontmatter, _ = extract_frontmatter(raw_md)
        patches = extract_image_patches_from_markdown(raw_md, draft_id=draft_id)
        tree = preview_chunk_markdown(doc_id=doc_id, raw_text=raw_md)
        summary = {
            "parent_count": tree.parent_count,
            "child_count": tree.child_count,
            "uncaptioned_image_count": tree.uncaptioned_image_count,
        }
        return patches, frontmatter, summary

    async def list_drafts(self, status: DraftStatus | None = None) -> DraftListResponse:
        """列出入库审核草稿队列。"""
        items = await self._store.list_drafts(status=status)
        return DraftListResponse(total=len(items), items=items)

    async def get_draft_detail(self, draft_id: str) -> DraftDetail:
        """获取草稿详情、Markdown 原文、暂存图片路径与切块树预览。"""
        draft = await self._require_draft(draft_id)
        staging_dir = resolve_staging_dir(draft.staging_dir)
        md_path = await asyncio.to_thread(find_staging_markdown, staging_dir, draft.doc_id)
        asset_paths = await asyncio.to_thread(list_staging_assets, staging_dir)

        markdown_content = ""
        frontmatter = dict(draft.doc_metadata)
        tree: ChunkTreePreview | None = None
        patches = _enrich_image_urls(draft.image_patches, draft_id)

        if md_path is not None:
            markdown_content = await asyncio.to_thread(md_path.read_text, "utf-8")
            parsed_fm, _ = extract_frontmatter(markdown_content)
            frontmatter = {**parsed_fm, **frontmatter}
            if not patches:
                patches = extract_image_patches_from_markdown(markdown_content, draft_id=draft_id)
            raw_tree = preview_chunk_markdown(doc_id=draft.doc_id, raw_text=markdown_content)
            stored_ann = await self._store.lookup_annotations_for_doc(draft.doc_id)
            tree = _apply_annotations_to_tree(raw_tree, stored_ann)

        return DraftDetail(
            **draft.model_dump(exclude={"image_patches"}),
            image_patches=patches,
            markdown_content=markdown_content,
            frontmatter=frontmatter,
            asset_paths=asset_paths,
            chunk_tree=tree,
        )

    async def resolve_draft_asset(self, draft_id: str, asset_path: str) -> Path:
        """安全解析暂存目录图片路径，严防路径穿越。"""
        draft = await self._require_draft(draft_id)
        staging_dir = resolve_staging_dir(draft.staging_dir)
        return await asyncio.to_thread(resolve_safe_asset_path, staging_dir, asset_path)

    async def preview_chunks(self, draft_id: str, payload: PreviewChunksRequest) -> ChunkTreePreview:
        """在内存中执行实时切块预览（无磁盘与向量库副作用）。"""
        draft = await self._require_draft(draft_id)
        staging_dir = resolve_staging_dir(draft.staging_dir)
        md_text = payload.markdown_content
        if md_text is None:
            md_path = await asyncio.to_thread(find_staging_markdown, staging_dir, draft.doc_id)
            if md_path is None:
                raise DraftValidationError("当前草稿尚未生成可预览的 Markdown 文档")
            md_text = await asyncio.to_thread(md_path.read_text, "utf-8")

        patched = apply_image_patches_to_markdown(md_text, payload.image_patches)
        if payload.doc_metadata:
            patched = upsert_frontmatter(patched, payload.doc_metadata)
        if payload.directives_by_heading:
            patched = apply_heading_directives(patched, payload.directives_by_heading)

        raw_tree = preview_chunk_markdown(doc_id=draft.doc_id, raw_text=patched)
        stored_ann = await self._store.lookup_annotations_for_doc(draft.doc_id)
        enriched = _apply_annotations_to_tree(raw_tree, stored_ann, payload.annotations)
        return enriched.model_copy(update={"effective_markdown": patched})

    async def approve_draft(self, draft_id: str, payload: ApproveDraftRequest) -> DraftDetail:
        """批准草稿：写回图注与 Frontmatter 至 .staging，落盘业务标注并标记为 approved。"""
        draft = await self._require_draft(draft_id)
        if draft.status in (DraftStatus.REJECTED, DraftStatus.PENDING_DELETE):
            raise DraftStateError(f"草稿状态 {draft.status.value} 不可执行批准操作")

        staging_dir = resolve_staging_dir(draft.staging_dir)
        md_path = await asyncio.to_thread(find_staging_markdown, staging_dir, draft.doc_id)
        raw_md = payload.markdown_content
        if raw_md is None:
            if md_path is None:
                raise DraftValidationError("草稿缺少 Markdown 内容，无法批准入库")
            raw_md = await asyncio.to_thread(md_path.read_text, "utf-8")

        fm_updates = {
            **payload.doc_metadata,
            **({"system_module": payload.system_module} if payload.system_module else {}),
            **({"version": payload.version} if payload.version else {}),
            **({"status": payload.doc_status} if payload.doc_status else {}),
        }
        updated_md = upsert_frontmatter(apply_image_patches_to_markdown(raw_md, payload.image_patches), fm_updates)
        target_md_path = md_path or (staging_dir / Path(draft.doc_id).name)
        await asyncio.to_thread(atomic_write_text, target_md_path, updated_md)

        tree = preview_chunk_markdown(doc_id=draft.doc_id, raw_text=updated_md)
        hash_by_heading = {p.heading_path: p.content_hash for p in tree.parents}
        normalized_anns = [
            ann.model_copy(update={"content_hash": ann.content_hash or hash_by_heading.get(ann.heading_path, "")})
            for ann in payload.annotations
        ]
        await self._store.save_annotations(draft.doc_id, normalized_anns)

        updated_draft = draft.model_copy(
            update={
                "status": DraftStatus.APPROVED,
                "image_patches": payload.image_patches or draft.image_patches,
                "doc_metadata": {**draft.doc_metadata, **fm_updates},
                "chunk_preview_summary": {
                    "parent_count": tree.parent_count,
                    "child_count": tree.child_count,
                    "ignored_parent_count": tree.ignored_parent_count,
                    "uncaptioned_image_count": tree.uncaptioned_image_count,
                },
                "updated_at": datetime.now(timezone.utc),
            }
        )
        await self._store.update_draft(updated_draft)
        logger.info("approve_draft draft_id=%s doc_id=%s", draft_id, draft.doc_id)
        return await self.get_draft_detail(draft_id)

    async def reject_draft(self, draft_id: str, payload: RejectDraftRequest) -> DraftSummary:
        """驳回草稿：清理暂存目录并将状态更新为 rejected。"""
        draft = await self._require_draft(draft_id)
        staging_dir = resolve_staging_dir(draft.staging_dir)
        await asyncio.to_thread(cleanup_staging_dir, self._staging_root, staging_dir)
        updated = draft.model_copy(
            update={
                "status": DraftStatus.REJECTED,
                "error_message": payload.reason.strip(),
                "updated_at": datetime.now(timezone.utc),
            }
        )
        result = await self._store.update_draft(updated)
        logger.info("reject_draft draft_id=%s reason=%s", draft_id, payload.reason.strip())
        return result

    async def list_online_docs(self, keyword: str = "") -> OnlineDocListResponse:
        """列出线上已入库文档与切片统计。"""
        items = await self._store.list_online_docs(
            keyword=keyword,
            index_namespace=self._settings.default_index_namespace,
        )
        return OnlineDocListResponse(total=len(items), items=items)

    async def delete_online_doc(self, doc_id: str) -> DeleteDocResponse:
        """下线/归档线上文档并入队 pending_delete 供 Worker 原子删库与重载。"""
        clean_doc_id = validate_doc_id(doc_id)
        archived_path = await asyncio.to_thread(
            archive_online_doc_files,
            self._data_root,
            self._archive_root,
            clean_doc_id,
        )
        now = datetime.now(timezone.utc)
        del_draft_id = f"{DRAFT_ID_PREFIX}del_{uuid.uuid4().hex[:8]}"
        del_draft = DraftSummary(
            draft_id=del_draft_id,
            doc_id=clean_doc_id,
            source_filename=clean_doc_id,
            staging_dir=archived_path,
            status=DraftStatus.PENDING_DELETE,
            risk_level=RiskLevel.HIGH,
            created_at=now,
            updated_at=now,
        )
        await self._store.create_draft(del_draft)
        logger.info("delete_online_doc doc_id=%s draft_id=%s archived=%s", clean_doc_id, del_draft_id, archived_path)
        return DeleteDocResponse(
            doc_id=clean_doc_id,
            draft_id=del_draft_id,
            status=DraftStatus.PENDING_DELETE.value,
            archived_path=archived_path,
            message="已归档文档并提交 pending_delete 任务，Worker 将在数秒内清理 PG 向量并热重载检索服务。",
        )

    async def trigger_scan(self) -> TriggerScanResponse:
        """写入巡检触发标记文件，通知后台 Worker 立即巡检 data/。"""
        trigger_path = self._staging_root / TRIGGER_SCAN_FILENAME
        payload = datetime.now(timezone.utc).isoformat()
        await asyncio.to_thread(atomic_write_text, trigger_path, payload)
        logger.info("trigger_scan marker=%s", trigger_path)
        return TriggerScanResponse(
            triggered=True,
            trigger_file=str(trigger_path),
            message="已触发目录巡检信号，后台 Worker 将在下一轮询周期执行增量同步。",
        )

    async def list_runs(self, limit: int = DEFAULT_RUNS_LIMIT) -> IngestionRunListResponse:
        """查询入库同步历史批次记录。"""
        items = await self._store.list_ingestion_runs(limit=limit)
        return IngestionRunListResponse(total=len(items), items=items)

    async def get_kb_state(self) -> KBStateSummary:
        """聚合 PG kb_state 与 retrieval_mcp (:8790/health) 在线 revision 状态。"""
        kb = await self._store.get_kb_state(index_namespace=self._settings.default_index_namespace)
        health_url = f"{self._settings.retrieval_mcp_admin_url.rstrip('/')}/health"
        try:
            resp = await self._http.get(health_url, timeout=_HEALTH_PROBE_TIMEOUT_SEC)
            if resp.status_code == 200:
                data = resp.json()
                return KBStateSummary(
                    vector_backend=str(data.get("vector_backend") or kb.vector_backend),
                    index_namespace=kb.index_namespace,
                    revision=int(data.get("loaded_revision") if data.get("loaded_revision") is not None else kb.revision),
                    embedding_model=str(data.get("embedding_model") or kb.embedding_model),
                    doc_count=int(data.get("doc_count") or 0),
                    chunk_count=int(data.get("chunk_count") or 0),
                    retrieval_online=True,
                )
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            logger.debug("probe retrieval_mcp health failed url=%s err=%s", health_url, exc)
        return kb
