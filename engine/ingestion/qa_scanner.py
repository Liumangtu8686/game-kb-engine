"""Markdown 质检底层行扫描、编码检查与链接/锚点解析辅助模块。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import posixpath
import re
from urllib.parse import unquote

from engine.ingestion.config import (
    ALLOWED_CONTROL_CHARS,
    ASCII_DEL,
    ASCII_SPACE,
    MAX_HEADING_LEVEL_QA,
    MIN_FENCE_LEN,
    NULL_BYTE,
    REPLACEMENT_CHAR,
)
from engine.ingestion.schemas import QAIssue, QARule, QASeverity, SourceDocument

_RE_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_RE_HEADING = re.compile(rf"^(#{{1,{MAX_HEADING_LEVEL_QA}}})\s+(.+?)\s*$")
_RE_MD_LINK = re.compile(r"!?\[([^\]]*)\]\(([^)\n]+)\)")
_RE_UNCLOSED_LINK = re.compile(r"!?\[[^\]]+\]\([^)\n]*$")
_RE_INLINE_CODE = re.compile(r"`[^`]*`")
_RE_EXTERNAL_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_RE_DISPLAY_MATH = re.compile(r"^\s*\$\$\s*$")
_RE_HTML_COMMENT_OPEN = re.compile(r"<!--")
_RE_HTML_COMMENT_CLOSE = re.compile(r"-->")
_RE_ANCHOR_STRIP = re.compile(r"[^\w\s-]")
_RE_MULTI_DASH = re.compile(r"-+")
_FRONTMATTER_DELIM = "---"
_FRONTMATTER_ALT_END = "..."


@dataclass(frozen=True)
class HeadingEntry:
    """扫描到的 Markdown 标题行记录。"""

    line: int
    level: int
    title: str


@dataclass
class DocScanState:
    """单篇文档去除代码块与 Frontmatter 后的结构扫描结果。"""

    active_lines: list[tuple[int, str]]
    headings: list[HeadingEntry]
    anchors: set[str]


def slugify_variants(title: str) -> set[str]:
    """生成 GitHub/Markdown 兼容的标题锚点变体集合。"""
    cleaned = _RE_ANCHOR_STRIP.sub("", title.strip().lower())
    raw_slug = cleaned.replace(" ", "-")
    collapsed = _RE_MULTI_DASH.sub("-", raw_slug).strip("-")
    return {v for v in (raw_slug, collapsed) if v}


def _strip_inline_code(line: str) -> str:
    return _RE_INLINE_CODE.sub("", line)


def _normalize_link_target(raw_target: str) -> str:
    target = raw_target.strip()
    if target.startswith("<") and ">" in target:
        return target[1 : target.index(">")].strip()
    parts = target.split()
    return parts[0] if parts else ""


def _resolve_rel_path(current_rel_path: str, link_path: str) -> str:
    base_dir = posixpath.dirname(current_rel_path.replace("\\", "/"))
    joined = posixpath.join(base_dir, unquote(link_path.replace("\\", "/")))
    return posixpath.normpath(joined).lstrip("./")


def _extract_frontmatter_end(lines: list[str]) -> tuple[int, bool]:
    if not lines or lines[0].strip() != _FRONTMATTER_DELIM:
        return 0, False
    for idx in range(1, len(lines)):
        if lines[idx].strip() in (_FRONTMATTER_DELIM, _FRONTMATTER_ALT_END):
            return idx + 1, False
    return len(lines), True


def check_document_encoding(doc: SourceDocument, issues: list[QAIssue]) -> None:
    """检查文档编码错误、空文档、\\ufffd 替换符、空字节与非法控制字符。"""
    for err in doc.encoding_errors:
        issues.append(
            QAIssue(
                doc_id=doc.doc_id,
                rel_path=doc.rel_path,
                line=1,
                rule=QARule.GARBLED_ENCODING,
                severity=QASeverity.ERROR,
                detail=f"文件解码失败: {err}",
            )
        )
    if not doc.raw_text.strip():
        issues.append(
            QAIssue(
                doc_id=doc.doc_id,
                rel_path=doc.rel_path,
                line=1,
                rule=QARule.EMPTY_DOCUMENT,
                severity=QASeverity.ERROR,
                detail="文档内容为空",
            )
        )
        return
    for line_no, line in enumerate(doc.raw_text.splitlines(), start=1):
        _check_line_chars(doc, line_no, line, issues)


def _check_line_chars(doc: SourceDocument, line_no: int, line: str, issues: list[QAIssue]) -> None:
    if REPLACEMENT_CHAR in line or NULL_BYTE in line:
        issues.append(
            QAIssue(
                doc_id=doc.doc_id,
                rel_path=doc.rel_path,
                line=line_no,
                rule=QARule.GARBLED_ENCODING,
                severity=QASeverity.ERROR,
                detail="检测到乱码替换符(\\ufffd)或空字节(\\x00)",
            )
        )
        return
    for ch in line:
        code = ord(ch)
        if (code < ASCII_SPACE and ch not in ALLOWED_CONTROL_CHARS) or code == ASCII_DEL:
            issues.append(
                QAIssue(
                    doc_id=doc.doc_id,
                    rel_path=doc.rel_path,
                    line=line_no,
                    rule=QARule.CONTROL_CHAR,
                    severity=QASeverity.ERROR,
                    detail=f"检测到非法控制字符 0x{code:02x}",
                )
            )
            return


def _step_fence(
    line: str,
    line_no: int,
    fence_char: str,
    fence_len: int,
    fence_line: int,
) -> tuple[bool, str, int, int]:
    fence_match = _RE_FENCE.match(line)
    if not fence_match:
        return False, fence_char, fence_len, fence_line
    marker = fence_match.group(1)
    if not fence_char:
        return True, marker[0], len(marker), line_no
    is_closing = (
        marker[0] == fence_char
        and len(marker) >= fence_len
        and not fence_match.group(2).strip()
    )
    if is_closing:
        return True, "", 0, 0
    return True, fence_char, fence_len, fence_line


def scan_structure_and_markers(doc: SourceDocument, issues: list[QAIssue]) -> DocScanState:
    """扫描围栏代码块、未闭合语法标记，并提取标题与锚点。"""
    lines = doc.raw_text.splitlines()
    body_start, unclosed_fm = _extract_frontmatter_end(lines)
    if unclosed_fm:
        issues.append(
            QAIssue(
                doc_id=doc.doc_id,
                rel_path=doc.rel_path,
                line=1,
                rule=QARule.UNCLOSED_MARKER,
                severity=QASeverity.ERROR,
                detail="YAML Frontmatter 起始分隔符 --- 未闭合",
            )
        )

    state = DocScanState(active_lines=[], headings=[], anchors=set())
    fence_char, fence_len, fence_line = "", 0, 0
    math_open_line, comment_open_line = 0, 0
    slug_counts: dict[str, int] = {}

    for idx in range(body_start, len(lines)):
        line_no, line = idx + 1, lines[idx]
        is_fence, fence_char, fence_len, fence_line = _step_fence(
            line, line_no, fence_char, fence_len, fence_line
        )
        if is_fence or fence_char:
            continue
        state.active_lines.append((line_no, line))
        if _RE_DISPLAY_MATH.match(line):
            math_open_line = 0 if math_open_line else line_no
        comment_open_line = _track_html_comment(doc, line, line_no, comment_open_line, issues)
        if _RE_UNCLOSED_LINK.search(_strip_inline_code(line)):
            issues.append(
                QAIssue(
                    doc_id=doc.doc_id,
                    rel_path=doc.rel_path,
                    line=line_no,
                    rule=QARule.UNCLOSED_MARKER,
                    severity=QASeverity.ERROR,
                    detail="Markdown 链接语法括号未闭合",
                )
            )
        _collect_heading(line, line_no, state, slug_counts)

    _finalize_unclosed_markers(doc, fence_line, math_open_line, comment_open_line, issues)
    return state


def _track_html_comment(
    doc: SourceDocument,
    line: str,
    line_no: int,
    comment_open_line: int,
    issues: list[QAIssue],
) -> int:
    cleaned = _strip_inline_code(line)
    opens = len(_RE_HTML_COMMENT_OPEN.findall(cleaned))
    closes = len(_RE_HTML_COMMENT_CLOSE.findall(cleaned))
    if closes > opens and comment_open_line == 0:
        issues.append(
            QAIssue(
                doc_id=doc.doc_id,
                rel_path=doc.rel_path,
                line=line_no,
                rule=QARule.UNCLOSED_MARKER,
                severity=QASeverity.ERROR,
                detail="存在多余的 HTML 注释闭合符 -->",
            )
        )
    if comment_open_line == 0 and opens > closes:
        return line_no
    if comment_open_line > 0 and closes > opens:
        return 0
    return comment_open_line


def _collect_heading(
    line: str,
    line_no: int,
    state: DocScanState,
    slug_counts: dict[str, int],
) -> None:
    match = _RE_HEADING.match(line)
    if not match:
        return
    level = len(match.group(1))
    title = match.group(2).strip()
    state.headings.append(HeadingEntry(line=line_no, level=level, title=title))
    for slug in slugify_variants(title):
        count = slug_counts.get(slug, 0)
        state.anchors.add(slug if count == 0 else f"{slug}-{count}")
        slug_counts[slug] = count + 1


def _finalize_unclosed_markers(
    doc: SourceDocument,
    fence_line: int,
    math_open_line: int,
    comment_open_line: int,
    issues: list[QAIssue],
) -> None:
    if fence_line >= 1:
        issues.append(
            QAIssue(
                doc_id=doc.doc_id,
                rel_path=doc.rel_path,
                line=fence_line,
                rule=QARule.UNCLOSED_CODE_FENCE,
                severity=QASeverity.ERROR,
                detail=f"代码块围栏（>={MIN_FENCE_LEN} 字符）未闭合",
            )
        )
    if math_open_line >= 1:
        issues.append(
            QAIssue(
                doc_id=doc.doc_id,
                rel_path=doc.rel_path,
                line=math_open_line,
                rule=QARule.UNCLOSED_MARKER,
                severity=QASeverity.ERROR,
                detail="公式块标记 $$ 未闭合",
            )
        )
    if comment_open_line >= 1:
        issues.append(
            QAIssue(
                doc_id=doc.doc_id,
                rel_path=doc.rel_path,
                line=comment_open_line,
                rule=QARule.UNCLOSED_MARKER,
                severity=QASeverity.ERROR,
                detail="HTML 注释标记 <!-- 未闭合",
            )
        )


def check_document_links(
    doc: SourceDocument,
    state: DocScanState,
    source_dir: Path | None,
    known_rel_paths: dict[str, SourceDocument],
    anchors_by_rel: dict[str, set[str]],
    issues: list[QAIssue],
) -> None:
    """校验文档内锚点与跨文件相对路径引用。"""
    for line_no, line in state.active_lines:
        cleaned = _strip_inline_code(line)
        for match in _RE_MD_LINK.finditer(cleaned):
            target = _normalize_link_target(match.group(2))
            if not target or _RE_EXTERNAL_SCHEME.match(target):
                continue
            _validate_single_link(
                doc, line_no, target, state, source_dir, known_rel_paths, anchors_by_rel, issues
            )


def _validate_single_link(
    doc: SourceDocument,
    line_no: int,
    target: str,
    state: DocScanState,
    source_dir: Path | None,
    known_rel_paths: dict[str, SourceDocument],
    anchors_by_rel: dict[str, set[str]],
    issues: list[QAIssue],
) -> None:
    if target.startswith("#"):
        anchor = unquote(target[1:]).lower()
        if anchor not in state.anchors:
            issues.append(
                QAIssue(
                    doc_id=doc.doc_id,
                    rel_path=doc.rel_path,
                    line=line_no,
                    rule=QARule.BROKEN_ANCHOR_LINK,
                    severity=QASeverity.ERROR,
                    detail=f"文档内锚点不存在: #{anchor}",
                )
            )
        return

    file_part, _, anchor_part = target.partition("#")
    resolved_rel = _resolve_rel_path(doc.rel_path, file_part)
    exists_in_batch = resolved_rel in known_rel_paths
    exists_on_disk = bool(
        source_dir is not None and ((source_dir / doc.rel_path).parent / unquote(file_part)).exists()
    )

    if not exists_in_batch and not exists_on_disk:
        issues.append(
            QAIssue(
                doc_id=doc.doc_id,
                rel_path=doc.rel_path,
                line=line_no,
                rule=QARule.BROKEN_INTERNAL_LINK,
                severity=QASeverity.ERROR,
                detail=f"内部引用文件不存在: {target}",
            )
        )
        return

    if anchor_part and exists_in_batch:
        anchor = unquote(anchor_part).lower()
        if anchor not in anchors_by_rel.get(resolved_rel, set()):
            issues.append(
                QAIssue(
                    doc_id=doc.doc_id,
                    rel_path=doc.rel_path,
                    line=line_no,
                    rule=QARule.BROKEN_ANCHOR_LINK,
                    severity=QASeverity.ERROR,
                    detail=f"目标文档 {resolved_rel} 中锚点不存在: #{anchor}",
                )
            )
