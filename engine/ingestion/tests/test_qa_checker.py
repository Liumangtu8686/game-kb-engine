"""MarkdownIngestionQAChecker 单元测试。"""
from __future__ import annotations

from pathlib import Path

from engine.ingestion.chunker import MarkdownDocChunker, compute_content_hash
from engine.ingestion.qa_checker import MarkdownIngestionQAChecker
from engine.ingestion.schemas import (
    ChildChunkRecord,
    DocumentRecord,
    ParsedDocumentBundle,
    QARule,
    QASeverity,
    SourceDocument,
)


def _make_doc(doc_id: str, rel_path: str, text: str, encoding_errors: list[str] | None = None) -> SourceDocument:
    return SourceDocument(
        doc_id=doc_id,
        rel_path=rel_path,
        raw_text=text,
        doc_hash=compute_content_hash(text),
        encoding_errors=encoding_errors or [],
    )


def test_qa_clean_document_passes(tmp_path: Path) -> None:
    img_dir = tmp_path / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    (img_dir / "flow.png").write_bytes(b"png")

    text = (
        "---\n"
        "version: v1.0\n"
        "system_module: gacha\n"
        "---\n"
        "# 抽卡系统设计\n\n"
        "## 核心规则\n\n"
        "### 保底机制\n"
        "详细保底规则见 [核心规则](#核心规则) 与 ![流程图](images/flow.png)。\n\n"
        "```python\n"
        "# 这不是一级标题\n"
        "x = 1\n"
        "```\n"
    )
    doc = _make_doc("gacha.md", "gacha.md", text)
    bundle = MarkdownDocChunker().parse(doc.doc_id, doc.rel_path, doc.raw_text)
    report = MarkdownIngestionQAChecker(source_dir=tmp_path).check([doc], [bundle])

    assert report.passed is True
    assert report.error_count == 0
    assert report.warning_count == 0
    assert report.issues == []


def test_qa_detects_encoding_and_control_chars() -> None:
    doc1 = _make_doc("bad1.md", "bad1.md", "# 标题\n\n正文包含乱码\ufffd字符\n")
    doc2 = _make_doc("bad2.md", "bad2.md", "# 标题\n\n正文包含空字节\x00和响铃\x07\n")
    doc3 = _make_doc("bad3.md", "bad3.md", "# 标题\n\n正文\n", encoding_errors=["utf-8 decode error"])

    report = MarkdownIngestionQAChecker().check([doc1, doc2, doc3])
    assert report.passed is False
    rules_by_doc = {(i.doc_id, i.rule, i.line) for i in report.issues}
    assert ("bad1.md", QARule.GARBLED_ENCODING, 3) in rules_by_doc
    assert ("bad2.md", QARule.GARBLED_ENCODING, 3) in rules_by_doc
    assert ("bad3.md", QARule.GARBLED_ENCODING, 1) in rules_by_doc

    doc4 = _make_doc("ctrl.md", "ctrl.md", "# 标题\n\n控制符\x07在这里\n")
    report4 = MarkdownIngestionQAChecker().check([doc4])
    assert report4.issues[0].rule == QARule.CONTROL_CHAR
    assert report4.issues[0].line == 3


def test_qa_detects_missing_h1_skipped_heading_and_empty_section() -> None:
    text = (
        "## 缺少一级标题的大章\n\n"
        "正文内容。\n\n"
        "#### 跳级标题\n\n"
        "内容。\n"
    )
    doc = _make_doc("hier.md", "hier.md", text)
    report = MarkdownIngestionQAChecker().check([doc])
    assert report.passed is False
    rules = [(i.rule, i.line, i.severity) for i in report.issues]
    assert (QARule.MISSING_H1, 1, QASeverity.ERROR) in rules
    assert (QARule.SKIPPED_HEADING_LEVEL, 1, QASeverity.ERROR) in rules
    assert (QARule.SKIPPED_HEADING_LEVEL, 5, QASeverity.ERROR) in rules

    empty_sec_doc = _make_doc(
        "empty_sec.md",
        "empty_sec.md",
        "# 主标题\n\n## 容器章节\n\n### 有效小节\n这里有正文。\n\n### 空白占位节\n",
    )
    rep2 = MarkdownIngestionQAChecker().check([empty_sec_doc])
    assert rep2.passed is True
    assert rep2.warning_count == 1
    assert rep2.issues[0].rule == QARule.EMPTY_SECTION
    assert rep2.issues[0].line == 8


def test_qa_detects_broken_internal_and_anchor_links(tmp_path: Path) -> None:
    doc_a = _make_doc(
        "a.md",
        "sub/a.md",
        (
            "# 文档A\n\n"
            "## 章节一\n"
            "坏文件链接：[缺失](./missing.md)\n"
            "坏页内锚点：[未知](#missing-anchor)\n"
            "坏跨文档锚点：[B的未知节](b.md#no-such-heading)\n"
            "好跨文档锚点：[B已知节](b.md#目标小节)\n"
            "外链不报错：[官网](https://example.com)\n"
        ),
    )
    doc_b = _make_doc("b.md", "sub/b.md", "# 文档B\n\n## 目标小节\n有效内容。\n")
    report = MarkdownIngestionQAChecker(source_dir=tmp_path).check([doc_a, doc_b])

    assert report.passed is False
    found = [(i.rule, i.line) for i in report.issues]
    assert (QARule.BROKEN_INTERNAL_LINK, 4) in found
    assert (QARule.BROKEN_ANCHOR_LINK, 5) in found
    assert (QARule.BROKEN_ANCHOR_LINK, 6) in found
    assert len(found) == 3


def test_qa_detects_unclosed_code_fence_and_markers() -> None:
    fence_doc = _make_doc("fence.md", "fence.md", "# 标题\n\n```python\nprint(1)\n")
    rep_fence = MarkdownIngestionQAChecker().check([fence_doc])
    assert rep_fence.passed is False
    assert rep_fence.issues[0].rule == QARule.UNCLOSED_CODE_FENCE
    assert rep_fence.issues[0].line == 3

    comment_doc = _make_doc("comment.md", "comment.md", "# 标题\n\n<!-- 未闭合注释\n正文。\n")
    rep_comment = MarkdownIngestionQAChecker().check([comment_doc])
    assert rep_comment.passed is False
    assert any(i.rule == QARule.UNCLOSED_MARKER and i.line == 3 for i in rep_comment.issues)

    math_doc = _make_doc("math.md", "math.md", "# 标题\n\n$$\nx = 1\n")
    rep_math = MarkdownIngestionQAChecker().check([math_doc])
    assert rep_math.passed is False
    assert any(i.rule == QARule.UNCLOSED_MARKER and i.line == 3 for i in rep_math.issues)

    fm_doc = _make_doc("fm.md", "fm.md", "---\nversion: 1\n# 标题\n正文。\n")
    rep_fm = MarkdownIngestionQAChecker().check([fm_doc])
    assert rep_fm.passed is False
    assert any(i.rule == QARule.UNCLOSED_MARKER and i.line == 1 for i in rep_fm.issues)


def test_qa_detects_empty_and_dangling_bundle_chunks() -> None:
    doc = _make_doc("chunk.md", "chunk.md", "# 标题\n\n正文内容。\n")
    bad_bundle = ParsedDocumentBundle(
        document=DocumentRecord(doc_id="chunk.md", rel_path="chunk.md", doc_hash=doc.doc_hash),
        parents=[],
        children=[
            ChildChunkRecord(
                child_id="chunk.md#0",
                parent_id="chunk.md#C99",
                doc_id="chunk.md",
                chunk_index=0,
                heading_path="",
                content="   ",
                char_len=3,
                content_hash="abc",
            )
        ],
    )
    report = MarkdownIngestionQAChecker().check([doc], [bad_bundle])
    assert report.passed is False
    rules = {i.rule for i in report.issues}
    assert QARule.EMPTY_CHUNK in rules
    assert QARule.DANGLING_PARENT_REF in rules
