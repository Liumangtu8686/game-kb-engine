"""纯 Python 内存级 Markdown 切块预览器（严禁导入 ingestion 或产生磁盘/索引副作用）。"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from typing import Any

from engine.config import (
    CHUNK_DIRECTIVE_SPLIT,
    DEFAULT_HASH_HEX_LEN,
    DEFAULT_PREVIEW_MAX_CHARS,
    DEFAULT_PREVIEW_MIN_CHARS,
    DEFAULT_PREVIEW_TAIL_MERGE_CHARS,
    DEFAULT_PREVIEW_TARGET_CHARS,
    UNCAPTIONED_MARKER,
)
from apps.workbench.ingestion_workbench.markdown_patches import (
    apply_heading_directives,
    apply_image_patches_to_markdown,
    extract_frontmatter,
    extract_image_patches_from_markdown,
    resolve_heading_path,
    split_headings_fence_aware,
    step_fence,
    strip_directives,
    upsert_frontmatter,
)
from apps.workbench.ingestion_workbench.schemas import (
    ChildChunkPreview,
    ChunkTreePreview,
    ParentChunkPreview,
)

_HEADING_PATH_SEP = " > "
_BLOCK_SEP = "\n\n"
_MIN_TABLE_LINES = 3
_TABLE_HEADER_LINES = 2


@dataclass
class _RawSection:
    level: int
    title: str
    body: str
    heading_path: str = ""
    is_ignored: bool = False
    has_split: bool = False
    has_merge_next: bool = False


@dataclass
class _PreviewUnit:
    level: int
    heading_path: str
    text: str
    force_split_after: bool = False
    is_ignored: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


def compute_content_hash(text: str, length: int = DEFAULT_HASH_HEX_LEN) -> str:
    """计算确定性 SHA-256 短哈希。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def _build_raw_sections(doc_id: str, body_text: str) -> list[_RawSection]:
    raw_tuples = split_headings_fence_aware(body_text)
    sections: list[_RawSection] = []
    path_stack: list[str] = []

    for level, title, body in raw_tuples:
        path, path_stack = resolve_heading_path(level, title, doc_id, path_stack)
        cleaned_body, has_ignore, has_merge, has_split = strip_directives(body)
        sections.append(
            _RawSection(
                level=level,
                title=title or doc_id,
                body=cleaned_body,
                heading_path=_HEADING_PATH_SEP.join(path),
                is_ignored=has_ignore,
                has_split=has_split,
                has_merge_next=has_merge,
            )
        )
    return _merge_adjacent_sections(sections)


def _merge_adjacent_sections(sections: list[_RawSection]) -> list[_RawSection]:
    if not sections:
        return []
    merged: list[_RawSection] = []
    idx = 0
    while idx < len(sections):
        cur = sections[idx]
        while cur.has_merge_next and idx + 1 < len(sections):
            nxt = sections[idx + 1]
            combined_body = _BLOCK_SEP.join(part for part in (cur.body, f"### {nxt.title}\n{nxt.body}".strip()) if part)
            cur = _RawSection(
                level=cur.level,
                title=f"{cur.title} + {nxt.title}",
                body=combined_body,
                heading_path=cur.heading_path,
                is_ignored=cur.is_ignored and nxt.is_ignored,
                has_split=cur.has_split or nxt.has_split,
                has_merge_next=nxt.has_merge_next,
            )
            idx += 1
        merged.append(cur)
        idx += 1
    return merged


def _split_table_block(block: str, max_size: int) -> list[str]:
    lines = block.splitlines()
    if len(lines) < _MIN_TABLE_LINES or not lines[0].strip().startswith("|"):
        return [block]
    header, rows = lines[:_TABLE_HEADER_LINES], lines[_TABLE_HEADER_LINES:]
    parts: list[str] = []
    cur = list(header)
    for row in rows:
        if len("\n".join(cur + [row])) > max_size and len(cur) > _TABLE_HEADER_LINES:
            parts.append("\n".join(cur))
            cur = list(header)
        cur.append(row)
    if len(cur) > _TABLE_HEADER_LINES:
        parts.append("\n".join(cur))
    return parts or [block]


def _atomic_blocks(body: str) -> list[str]:
    blocks: list[str] = []
    buf: list[str] = []
    fence_char, fence_len = "", 0
    for line in body.splitlines():
        is_fence, fence_char, fence_len = step_fence(line, fence_char, fence_len)
        if is_fence or fence_char:
            buf.append(line)
            continue
        if line.strip() == CHUNK_DIRECTIVE_SPLIT:
            if buf:
                blocks.append("\n".join(buf))
                buf = []
            blocks.append(CHUNK_DIRECTIVE_SPLIT)
            continue
        if not line.strip():
            if buf:
                blocks.append("\n".join(buf))
                buf = []
            continue
        buf.append(line)
    if buf:
        blocks.append("\n".join(buf))
    return blocks


def _section_to_units(sec: _RawSection, max_chars: int) -> list[_PreviewUnit]:
    units: list[_PreviewUnit] = []
    for blk in _atomic_blocks(sec.body):
        if blk == CHUNK_DIRECTIVE_SPLIT:
            if units:
                units[-1].force_split_after = True
            continue
        for part in _split_table_block(blk, max_chars):
            clean_part = part.strip()
            if not clean_part:
                continue
            units.append(
                _PreviewUnit(
                    level=sec.level,
                    heading_path=sec.heading_path,
                    text=clean_part,
                    is_ignored=sec.is_ignored,
                )
            )
    return units


def _pack_section_children(
    sec: _RawSection,
    doc_id: str,
    start_idx: int,
    target_chars: int,
    max_chars: int,
    tail_merge_chars: int,
) -> list[ChildChunkPreview]:
    units = _section_to_units(sec, max_chars)
    if not units:
        return []
    raw_groups: list[tuple[str, bool]] = []
    cur: list[_PreviewUnit] = []

    for unit in units:
        cur_text = _BLOCK_SEP.join(u.text for u in cur)
        if cur and len(cur_text) + len(_BLOCK_SEP) + len(unit.text) > max_chars:
            raw_groups.append((cur_text, False))
            cur = []
        cur.append(unit)
        joined = _BLOCK_SEP.join(u.text for u in cur)
        if unit.force_split_after or len(joined) >= target_chars:
            raw_groups.append((joined, unit.force_split_after))
            cur = []
    if cur:
        raw_groups.append((_BLOCK_SEP.join(u.text for u in cur), False))

    if len(raw_groups) >= 2 and not raw_groups[-2][1] and len(raw_groups[-1][0]) < tail_merge_chars:
        last_text, _ = raw_groups.pop()
        prev_text, prev_forced = raw_groups.pop()
        raw_groups.append((f"{prev_text}{_BLOCK_SEP}{last_text}", prev_forced))

    return [
        ChildChunkPreview(
            child_id=f"{doc_id}#{start_idx + offset}",
            chunk_index=start_idx + offset,
            heading_path=sec.heading_path,
            content=text,
            char_len=len(text),
            content_hash=compute_content_hash(text),
            is_ignored=sec.is_ignored,
        )
        for offset, (text, _) in enumerate(raw_groups)
    ]


def preview_chunk_markdown(
    doc_id: str,
    raw_text: str,
    target_chars: int = DEFAULT_PREVIEW_TARGET_CHARS,
    max_chars: int = DEFAULT_PREVIEW_MAX_CHARS,
    min_chars: int = DEFAULT_PREVIEW_MIN_CHARS,
    tail_merge_chars: int = DEFAULT_PREVIEW_TAIL_MERGE_CHARS,
) -> ChunkTreePreview:
    """对 Markdown 原文执行无副作用父子切块预览，支持 ignore/merge-next/split 指令。"""
    _ = min_chars
    frontmatter, body_text = extract_frontmatter(raw_text)
    sections = _build_raw_sections(doc_id, body_text)
    parents: list[ParentChunkPreview] = []
    child_cursor = 0

    for idx, sec in enumerate(sections):
        if sec.level == 1 and not sec.body.strip():
            continue
        children = _pack_section_children(
            sec=sec,
            doc_id=doc_id,
            start_idx=child_cursor,
            target_chars=target_chars,
            max_chars=max_chars,
            tail_merge_chars=tail_merge_chars,
        )
        child_cursor += len(children)
        prefix = "#" * max(1, sec.level)
        parent_text = f"{prefix} {sec.title}\n{sec.body}".strip() if sec.level > 0 else sec.body.strip()
        parents.append(
            ParentChunkPreview(
                parent_id=f"{doc_id}#P{idx + 1}",
                level=sec.level,
                heading_path=sec.heading_path,
                content=parent_text,
                char_len=len(parent_text),
                content_hash=compute_content_hash(parent_text),
                is_ignored=sec.is_ignored,
                has_split_directive=sec.has_split,
                has_merge_next_directive=sec.has_merge_next,
                children=children,
            )
        )

    total_children = sum(len(p.children) for p in parents)
    ignored_parents = sum(1 for p in parents if p.is_ignored)
    uncaptioned_count = raw_text.count(UNCAPTIONED_MARKER)
    return ChunkTreePreview(
        doc_id=doc_id,
        frontmatter=frontmatter,
        parent_count=len(parents),
        child_count=total_children,
        ignored_parent_count=ignored_parents,
        uncaptioned_image_count=uncaptioned_count,
        parents=parents,
    )


__all__ = [
    "apply_heading_directives",
    "apply_image_patches_to_markdown",
    "compute_content_hash",
    "extract_frontmatter",
    "extract_image_patches_from_markdown",
    "preview_chunk_markdown",
    "upsert_frontmatter",
]
