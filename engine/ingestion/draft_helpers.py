"""草稿状态机底层文件原子落盘、归档、风险评估与 /admin/reload 通知辅助模块。"""
from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import shutil
from typing import Any, Sequence

import httpx

from engine.ingestion.config import (
    ADMIN_TOKEN_HEADER,
    ARCHIVE_DIR_NAME,
    DEFAULT_RELOAD_HTTP_TIMEOUT_SEC,
    STAGING_DIR_NAME,
)
from engine.ingestion.schemas import (
    AgentAuditReport,
    AnnotationInheritanceResult,
    DraftRiskLevel,
    DraftStatus,
    IngestionDraftRecord,
    IngestionQAReport,
    ParsedDocumentBundle,
    ReviewAgentResult,
)

logger = logging.getLogger(__name__)


def row_to_draft_record(row: tuple[Any, ...]) -> IngestionDraftRecord:
    """将 ingestion_drafts 查询行映射为强类型 IngestionDraftRecord。"""
    (
        draft_id, doc_id, source_filename, staging_dir, status_raw, risk_raw,
        qa_rep, audit_rep, img_patches, preview, doc_meta, err_msg, created_at, updated_at,
    ) = row
    return IngestionDraftRecord(
        draft_id=str(draft_id),
        doc_id=str(doc_id),
        source_filename=str(source_filename),
        staging_dir=str(staging_dir),
        status=DraftStatus(str(status_raw)),
        risk_level=DraftRiskLevel(str(risk_raw or DraftRiskLevel.MEDIUM.value)),
        qa_report=dict(qa_rep) if isinstance(qa_rep, dict) else {},
        agent_audit_report=dict(audit_rep) if isinstance(audit_rep, dict) else {},
        image_patches=list(img_patches) if isinstance(img_patches, list) else [],
        chunk_preview_summary=dict(preview) if isinstance(preview, dict) else {},
        doc_metadata=dict(doc_meta) if isinstance(doc_meta, dict) else {},
        error_message=str(err_msg or ""),
        created_at=created_at,
        updated_at=updated_at,
    )


def compute_draft_risk(
    qa_report: IngestionQAReport,
    review_res: ReviewAgentResult,
    clean_stats: dict[str, Any],
) -> DraftRiskLevel:
    """按 QA 告警、未补图注、数值/命名风险评估草稿风险等级。"""
    audit: AgentAuditReport = review_res.audit_report
    if (
        qa_report.warning_count > 0
        or review_res.uncaptioned_image_count > 0
        or audit.numeric_risks
        or audit.naming_inconsistencies
    ):
        return DraftRiskLevel.HIGH
    if (
        int(clean_stats.get("images_extracted", 0)) > 0
        or review_res.image_patches
        or audit.placeholders
        or audit.chunk_split_risks
    ):
        return DraftRiskLevel.MEDIUM
    return DraftRiskLevel.LOW


def build_chunk_preview_summary(
    bundle: ParsedDocumentBundle,
    inheritance: AnnotationInheritanceResult,
    uncaptioned_count: int,
) -> dict[str, Any]:
    """构建审核台切块树预览摘要与标注继承统计。"""
    ignored_children = sum(1 for c in bundle.children if c.is_ignored)
    return {
        "doc_id": bundle.document.doc_id,
        "doc_hash": bundle.document.doc_hash,
        "parent_count": len(bundle.parents),
        "child_count": len(bundle.children),
        "ignored_child_count": ignored_children,
        "uncaptioned_image_count": uncaptioned_count,
        "inherited_annotations": inheritance.inherited_count,
        "reconfirm_annotations": inheritance.reconfirm_count,
        "chunks": [
            {
                "child_id": c.child_id,
                "parent_id": c.parent_id,
                "heading_path": c.heading_path,
                "char_len": c.char_len,
                "content_hash": c.content_hash,
                "is_ignored": c.is_ignored,
            }
            for c in bundle.children
        ],
    }


def collect_section_hashes(bundle: ParsedDocumentBundle) -> list[tuple[str, str]]:
    """收集父块与子块的 (heading_path, content_hash) 对用于标注继承比对。"""
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in [*bundle.parents, *bundle.children]:
        key = (item.heading_path, item.content_hash)
        if key not in seen:
            seen.add(key)
            pairs.append(key)
    return pairs


def promote_staging_to_data(
    staging_dir: Path,
    source_dir: Path,
    doc_id: str,
) -> Path:
    """使用 os.replace 将暂存目录规范 .md 与 images/ 原子落盘至 data/<doc_stem>/。"""
    doc_stem = Path(doc_id).stem
    target_dir = source_dir / doc_stem
    target_dir.mkdir(parents=True, exist_ok=True)
    src_md = staging_dir / doc_id
    dst_md = target_dir / doc_id
    if src_md.exists():
        os.replace(str(src_md), str(dst_md))

    src_images = staging_dir / "images"
    if src_images.exists() and src_images.is_dir():
        dst_images = target_dir / "images"
        dst_images.mkdir(parents=True, exist_ok=True)
        for img_file in sorted(src_images.iterdir()):
            if img_file.is_file():
                os.replace(str(img_file), str(dst_images / img_file.name))

    shutil.rmtree(staging_dir, ignore_errors=True)
    return target_dir


def archive_doc_files(source_dir: Path, doc_id: str) -> Path | None:
    """将 data/ 下目标文档目录或单文件安全移入 data/.archive/<stem>_<ts>/。"""
    doc_stem = Path(doc_id).stem
    ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    archive_root = source_dir / ARCHIVE_DIR_NAME
    archive_dest = archive_root / f"{doc_stem}_{ts}"

    candidate_dir = source_dir / doc_stem
    if candidate_dir.exists() and candidate_dir.is_dir():
        archive_root.mkdir(parents=True, exist_ok=True)
        os.replace(str(candidate_dir), str(archive_dest))
        return archive_dest

    matches = _find_doc_files(source_dir, doc_id)
    if not matches:
        return None
    archive_dest.mkdir(parents=True, exist_ok=True)
    for file_path in matches:
        os.replace(str(file_path), str(archive_dest / file_path.name))
    return archive_dest


def _find_doc_files(source_dir: Path, doc_id: str) -> list[Path]:
    found: list[Path] = []
    if not source_dir.exists():
        return found
    for path in sorted(source_dir.rglob(doc_id)):
        if STAGING_DIR_NAME in path.parts or ARCHIVE_DIR_NAME in path.parts:
            continue
        if path.is_file():
            found.append(path)
    return found


def notify_retrieval_reload(
    retrieval_mcp_url: str,
    admin_token: str = "",
    timeout_sec: float = DEFAULT_RELOAD_HTTP_TIMEOUT_SEC,
    http_client: httpx.Client | None = None,
) -> bool:
    """通知 retrieval_mcp (:8790) /admin/reload 预热缓存（离线仅 warn，不阻断入库）。"""
    base = retrieval_mcp_url.strip().rstrip("/")
    if not base:
        return False
    endpoint = f"{base}/admin/reload"
    headers = {ADMIN_TOKEN_HEADER: admin_token} if admin_token else {}
    try:
        if http_client is not None:
            resp = http_client.post(endpoint, headers=headers)
            resp.raise_for_status()
            return True
        with httpx.Client(trust_env=False, timeout=timeout_sec) as client:
            resp = client.post(endpoint, headers=headers)
            resp.raise_for_status()
            return True
    except Exception as exc:
        logger.warning("retrieval_mcp reload notify failed endpoint=%s err=%s", endpoint, exc)
        return False
