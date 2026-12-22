"""增量文档同步底层扫描、文件读取与单篇 QA 隔离分区辅助模块。"""
from __future__ import annotations

from pathlib import Path
import time
from typing import Any, Sequence

from engine.ingestion.chunker import compute_content_hash
from engine.ingestion.config import ARCHIVE_DIR_NAME, MARKDOWN_EXTENSION, STAGING_DIR_NAME
from engine.ingestion.exceptions import IngestionParseError
from engine.ingestion.schemas import (
    ExistingDocState,
    IngestionQAReport,
    ParsedDocumentBundle,
    QASeverity,
    SourceDocument,
)

_SKIPPED_DIR_NAMES = frozenset({STAGING_DIR_NAME, ARCHIVE_DIR_NAME, "__pycache__"})


def normalize_text(raw: str) -> str:
    return raw.replace("\r\n", "\n").replace("\r", "\n")


def is_ignored_dir(rel_parts: tuple[str, ...]) -> bool:
    return any(part in _SKIPPED_DIR_NAMES for part in rel_parts[:-1])


def read_single_source_doc(path: Path, doc_id: str, rel_path: str) -> SourceDocument:
    raw_bytes = path.read_bytes()
    encoding_errors: list[str] = []
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        encoding_errors.append(str(exc))
        raw_text = raw_bytes.decode("utf-8", errors="replace")
    normalized = normalize_text(raw_text)
    return SourceDocument(
        doc_id=doc_id,
        rel_path=rel_path,
        raw_text=normalized,
        doc_hash=compute_content_hash(normalized),
        encoding_errors=encoding_errors,
    )


def load_source_documents(
    source_dir: Path,
    quiet_sec: float = 0.0,
) -> tuple[list[SourceDocument], set[str]]:
    """扫描源目录下所有合法 Markdown（自动跳过 .staging/.archive 与静默窗内文件）。"""
    if not source_dir.exists() or not source_dir.is_dir():
        raise IngestionParseError(f"源文档目录不存在或不可访问: {source_dir}")

    now_ts = time.time()
    docs: list[SourceDocument] = []
    quiet_skipped: set[str] = set()
    seen_ids: dict[str, str] = {}

    for path in sorted(source_dir.rglob(f"*{MARKDOWN_EXTENSION}")):
        rel_obj = path.relative_to(source_dir)
        if is_ignored_dir(rel_obj.parts):
            continue
        rel_path = rel_obj.as_posix()
        doc_id = rel_path
        if quiet_sec > 0 and (now_ts - path.stat().st_mtime) < quiet_sec:
            quiet_skipped.add(doc_id)
            continue
        if doc_id in seen_ids:
            raise IngestionParseError(
                f"检测到重名文档 doc_id={doc_id}: {seen_ids[doc_id]} 与 {rel_path}"
            )
        seen_ids[doc_id] = rel_path
        docs.append(read_single_source_doc(path, doc_id, rel_path))
    return docs, quiet_skipped


def is_bundle_modified(
    doc: SourceDocument,
    bundle: ParsedDocumentBundle,
    existing: ExistingDocState,
) -> bool:
    if doc.doc_hash != existing.doc_hash:
        return True
    if existing.parent_hashes:
        cur_parents = {p.parent_id: p.content_hash for p in bundle.parents}
        if cur_parents != existing.parent_hashes:
            return True
    if existing.child_hashes:
        cur_children = {m.child_id: m.content_hash for m in bundle.mappings}
        if cur_children != existing.child_hashes:
            return True
    return False


def partition_qa_results(
    source_docs: Sequence[SourceDocument],
    bundles: Sequence[ParsedDocumentBundle],
    qa_report: IngestionQAReport,
) -> tuple[list[SourceDocument], list[ParsedDocumentBundle], list[dict[str, Any]]]:
    """将单篇文档按 QA 错报情况隔离拆分为合格集合与跳过记录。"""
    errors_by_doc: dict[str, list[dict[str, Any]]] = {}
    for issue in qa_report.issues:
        if issue.severity == QASeverity.ERROR:
            errors_by_doc.setdefault(issue.doc_id, []).append(
                {"line": issue.line, "rule": issue.rule.value, "detail": issue.detail}
            )
    valid_docs: list[SourceDocument] = []
    valid_bundles: list[ParsedDocumentBundle] = []
    skipped_docs: list[dict[str, Any]] = []
    for doc, bundle in zip(source_docs, bundles):
        errs = errors_by_doc.get(doc.doc_id)
        if errs:
            skipped_docs.append({"doc_id": doc.doc_id, "rel_path": doc.rel_path, "errors": errs})
        else:
            valid_docs.append(doc)
            valid_bundles.append(bundle)
    return valid_docs, valid_bundles, skipped_docs
