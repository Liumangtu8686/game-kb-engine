"""Markdown 入库自动化质检门禁实现。"""
from __future__ import annotations

from pathlib import Path
from typing import Sequence

from engine.ingestion.config import DEFAULT_MAX_CHILD_HARD_LIMIT
from engine.ingestion.interfaces import BaseQAChecker
from engine.ingestion.qa_scanner import (
    DocScanState,
    HeadingEntry,
    check_document_encoding,
    check_document_links,
    scan_structure_and_markers,
)
from engine.ingestion.schemas import (
    IngestionQAReport,
    ParsedDocumentBundle,
    QAIssue,
    QARule,
    QASeverity,
    SourceDocument,
)


class MarkdownIngestionQAChecker(BaseQAChecker):
    """基于规则的 Markdown 入库质检器（编码、标题层级、空块、断链、未闭合语法）。"""

    def __init__(
        self,
        source_dir: Path | None = None,
        max_child_hard_limit: int = DEFAULT_MAX_CHILD_HARD_LIMIT,
        strict_empty_sections: bool = False,
        fail_on_warnings: bool = False,
    ) -> None:
        self._source_dir = source_dir
        self._max_child_hard_limit = max_child_hard_limit
        self._empty_section_severity = (
            QASeverity.ERROR if strict_empty_sections else QASeverity.WARNING
        )
        self._fail_on_warnings = fail_on_warnings

    def check(
        self,
        docs: Sequence[SourceDocument],
        bundles: Sequence[ParsedDocumentBundle] | None = None,
    ) -> IngestionQAReport:
        issues: list[QAIssue] = []
        scan_map: dict[str, DocScanState] = {}
        known_rel_paths = {d.rel_path.replace("\\", "/"): d for d in docs}

        for doc in docs:
            check_document_encoding(doc, issues)
            scan_map[doc.doc_id] = scan_structure_and_markers(doc, issues)

        anchors_by_rel = {
            doc.rel_path.replace("\\", "/"): scan_map[doc.doc_id].anchors for doc in docs
        }
        for doc in docs:
            state = scan_map[doc.doc_id]
            self._check_heading_hierarchy(doc, state.headings, state.active_lines, issues)
            check_document_links(
                doc, state, self._source_dir, known_rel_paths, anchors_by_rel, issues
            )

        if bundles is not None:
            doc_rel_map = {d.doc_id: d.rel_path for d in docs}
            for bundle in bundles:
                rel_path = doc_rel_map.get(bundle.document.doc_id, bundle.document.rel_path)
                self._check_bundle(bundle, rel_path, issues)

        error_count = sum(1 for item in issues if item.severity == QASeverity.ERROR)
        warning_count = sum(1 for item in issues if item.severity == QASeverity.WARNING)
        passed = error_count == 0 and (not self._fail_on_warnings or warning_count == 0)
        return IngestionQAReport(
            passed=passed,
            total_docs=len(docs),
            error_count=error_count,
            warning_count=warning_count,
            issues=issues,
        )

    def _check_heading_hierarchy(
        self,
        doc: SourceDocument,
        headings: list[HeadingEntry],
        active_lines: list[tuple[int, str]],
        issues: list[QAIssue],
    ) -> None:
        if not doc.raw_text.strip():
            return
        if not any(h.level == 1 for h in headings):
            issues.append(
                QAIssue(
                    doc_id=doc.doc_id,
                    rel_path=doc.rel_path,
                    line=1,
                    rule=QARule.MISSING_H1,
                    severity=QASeverity.ERROR,
                    detail="缺少一级标题（# H1）",
                )
            )
        self._check_skipped_levels(doc, headings, issues)
        self._check_empty_sections(doc, headings, active_lines, issues)

    def _check_skipped_levels(
        self,
        doc: SourceDocument,
        headings: list[HeadingEntry],
        issues: list[QAIssue],
    ) -> None:
        prev_level = 0
        for entry in headings:
            if prev_level == 0 and entry.level > 1:
                issues.append(
                    QAIssue(
                        doc_id=doc.doc_id,
                        rel_path=doc.rel_path,
                        line=entry.line,
                        rule=QARule.SKIPPED_HEADING_LEVEL,
                        severity=QASeverity.ERROR,
                        detail=f"在 H1 出现前使用了 H{entry.level} 标题: {entry.title}",
                    )
                )
            elif prev_level > 0 and entry.level > prev_level + 1:
                issues.append(
                    QAIssue(
                        doc_id=doc.doc_id,
                        rel_path=doc.rel_path,
                        line=entry.line,
                        rule=QARule.SKIPPED_HEADING_LEVEL,
                        severity=QASeverity.ERROR,
                        detail=f"标题跳级 H{prev_level} -> H{entry.level}: {entry.title}",
                    )
                )
            prev_level = entry.level

    def _check_empty_sections(
        self,
        doc: SourceDocument,
        headings: list[HeadingEntry],
        active_lines: list[tuple[int, str]],
        issues: list[QAIssue],
    ) -> None:
        for idx, entry in enumerate(headings):
            next_entry = headings[idx + 1] if idx + 1 < len(headings) else None
            end_line = next_entry.line if next_entry else float("inf")
            has_body = any(
                entry.line < ln < end_line and text.strip()
                for ln, text in active_lines
            )
            has_child = next_entry is not None and next_entry.level > entry.level
            if not has_body and not has_child:
                issues.append(
                    QAIssue(
                        doc_id=doc.doc_id,
                        rel_path=doc.rel_path,
                        line=entry.line,
                        rule=QARule.EMPTY_SECTION,
                        severity=self._empty_section_severity,
                        detail=f"空章节（无正文且无子节）: {entry.title}",
                    )
                )

    def _check_bundle(
        self,
        bundle: ParsedDocumentBundle,
        rel_path: str,
        issues: list[QAIssue],
    ) -> None:
        doc_id = bundle.document.doc_id
        parent_ids = {p.parent_id for p in bundle.parents}
        for parent in bundle.parents:
            if not parent.content.strip() or not parent.heading_path.strip():
                issues.append(
                    QAIssue(
                        doc_id=doc_id,
                        rel_path=rel_path,
                        line=1,
                        rule=QARule.EMPTY_CHUNK,
                        severity=QASeverity.ERROR,
                        detail=f"存在空父块或空标题路径: {parent.parent_id}",
                    )
                )
        for child in bundle.children:
            if not child.content.strip() or not child.heading_path.strip():
                issues.append(
                    QAIssue(
                        doc_id=doc_id,
                        rel_path=rel_path,
                        line=1,
                        rule=QARule.EMPTY_CHUNK,
                        severity=QASeverity.ERROR,
                        detail=f"存在空子块或空标题路径: {child.child_id}",
                    )
                )
            if child.parent_id not in parent_ids:
                issues.append(
                    QAIssue(
                        doc_id=doc_id,
                        rel_path=rel_path,
                        line=1,
                        rule=QARule.DANGLING_PARENT_REF,
                        severity=QASeverity.ERROR,
                        detail=f"子块 {child.child_id} 指向不存在的父块 {child.parent_id}",
                    )
                )
            if child.char_len > self._max_child_hard_limit:
                issues.append(
                    QAIssue(
                        doc_id=doc_id,
                        rel_path=rel_path,
                        line=1,
                        rule=QARule.OVERSIZED_CHUNK,
                        severity=QASeverity.WARNING,
                        detail=f"子块 {child.child_id} 长度 {child.char_len} 超过硬上限 {self._max_child_hard_limit}",
                    )
                )
