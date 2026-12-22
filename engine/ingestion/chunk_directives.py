"""Markdown 切分控制指令解析与待看图占位符清理辅助模块。"""
from __future__ import annotations

from dataclasses import dataclass
import re

from engine.ingestion.config import UNCAPTIONED_MARKER

RE_DIRECTIVE_IGNORE = re.compile(r"<!--\s*chunk:ignore\s*-->", re.IGNORECASE)
RE_DIRECTIVE_MERGE = re.compile(r"<!--\s*chunk:merge-next\s*-->", re.IGNORECASE)
RE_DIRECTIVE_SPLIT = re.compile(r"<!--\s*chunk:split\s*-->", re.IGNORECASE)
RE_ALL_CHUNK_DIRECTIVES = re.compile(
    r"<!--\s*chunk:(?:ignore|merge-next|split)\s*-->",
    re.IGNORECASE,
)

_RE_PLACEHOLDER_LINE = re.compile(
    rf"^\s*(?:>\s*)?(?:图示说明[^\n]*?[：:]\s*)?{re.escape(UNCAPTIONED_MARKER)}(?:[—\-]+[^\n]*)?\s*$"
)
_RE_INLINE_PLACEHOLDER = re.compile(
    rf"{re.escape(UNCAPTIONED_MARKER)}(?:[—\-]+[^\s，。；,.;]+)?"
)
_RE_MULTI_BLANK = re.compile(r"\n{3,}")


@dataclass
class DirectiveBlock:
    """带切分指令标记的原子正文块。"""

    text: str
    is_ignored: bool = False
    merge_next: bool = False
    split_before: bool = False


def strip_uncaptioned_placeholders(text: str) -> tuple[str, int]:
    """剥离待看图补充占位文本并统计未补图注数量。"""
    count = text.count(UNCAPTIONED_MARKER)
    if count == 0:
        return text, 0
    kept_lines: list[str] = []
    for line in text.splitlines():
        if _RE_PLACEHOLDER_LINE.match(line):
            continue
        cleaned = _RE_INLINE_PLACEHOLDER.sub("", line).rstrip()
        if cleaned.strip() or not line.strip():
            kept_lines.append(cleaned)
    joined = "\n".join(kept_lines)
    joined = _RE_MULTI_BLANK.sub("\n\n", joined).strip()
    return joined, count


def build_clean_search_text(text: str) -> str:
    """生成用于向量编码与 BM25 的纯净检索文本（移除控制指令与待看图补充）。"""
    no_dir = RE_ALL_CHUNK_DIRECTIVES.sub("", text)
    cleaned, _ = strip_uncaptioned_placeholders(no_dir)
    return _RE_MULTI_BLANK.sub("\n\n", cleaned).strip()


def _strip_directives(text: str) -> str:
    cleaned = RE_ALL_CHUNK_DIRECTIVES.sub("", text)
    return _RE_MULTI_BLANK.sub("\n\n", cleaned).strip()


def _merge_image_captions_with_directives(blocks: list[DirectiveBlock]) -> list[DirectiveBlock]:
    merged: list[DirectiveBlock] = []
    idx = 0
    while idx < len(blocks):
        blk = blocks[idx]
        if (
            blk.text.strip().startswith("![")
            and idx + 1 < len(blocks)
            and blocks[idx + 1].text.strip().startswith(">")
        ):
            nxt = blocks[idx + 1]
            blk = DirectiveBlock(
                text=f"{blk.text}\n{nxt.text}",
                is_ignored=blk.is_ignored or nxt.is_ignored,
                merge_next=blk.merge_next or nxt.merge_next,
                split_before=blk.split_before,
            )
            idx += 1
        merged.append(blk)
        idx += 1
    return merged


def _flush_block_buf(
    buf: list[str],
    state: dict[str, bool],
    blocks: list[DirectiveBlock],
) -> None:
    if not buf:
        return
    raw_blk = "\n".join(buf)
    buf.clear()
    has_ignore = bool(RE_DIRECTIVE_IGNORE.search(raw_blk))
    has_merge = bool(RE_DIRECTIVE_MERGE.search(raw_blk))
    has_split = bool(RE_DIRECTIVE_SPLIT.search(raw_blk))
    clean_blk = _strip_directives(raw_blk)
    if not clean_blk:
        if has_ignore:
            state["pending_ignore"] = True
        if has_merge and blocks:
            blocks[-1].merge_next = True
        elif has_merge:
            state["section_merge_next"] = True
        if has_split:
            state["pending_split"] = True
        return
    blocks.append(
        DirectiveBlock(
            text=clean_blk,
            is_ignored=state["section_ignored"] or state["pending_ignore"] or has_ignore,
            merge_next=has_merge,
            split_before=state["pending_split"] or has_split,
        )
    )
    state["pending_ignore"] = False
    state["pending_split"] = False


def extract_section_blocks(
    body: str,
    step_fence_fn: object,
) -> tuple[list[DirectiveBlock], bool, bool]:
    """提取节内原子块并解析 chunk:ignore / chunk:merge-next / chunk:split 指令。"""
    lines = body.strip().splitlines()
    blocks: list[DirectiveBlock] = []
    buf: list[str] = []
    fence_char, fence_len = "", 0
    state = {"section_ignored": False, "pending_ignore": False, "pending_split": False, "section_merge_next": False}
    seen_real_text = False

    for line in lines:
        is_fence, fence_char, fence_len = step_fence_fn(line, fence_char, fence_len)  # type: ignore[operator]
        if is_fence or fence_char:
            buf.append(line)
            seen_real_text = True
            continue
        stripped = line.strip()
        if not stripped:
            _flush_block_buf(buf, state, blocks)
            continue
        if RE_DIRECTIVE_IGNORE.fullmatch(stripped) and not seen_real_text:
            state["section_ignored"] = True
            continue
        if RE_DIRECTIVE_SPLIT.fullmatch(stripped):
            _flush_block_buf(buf, state, blocks)
            state["pending_split"] = True
            continue
        if RE_DIRECTIVE_MERGE.fullmatch(stripped):
            _flush_block_buf(buf, state, blocks)
            if blocks:
                blocks[-1].merge_next = True
            else:
                state["section_merge_next"] = True
            continue
        buf.append(line)
        seen_real_text = True

    _flush_block_buf(buf, state, blocks)
    merged = _merge_image_captions_with_directives(blocks)
    if state["section_merge_next"] and merged:
        merged[-1].merge_next = True
    return merged, state["section_ignored"], state["section_merge_next"]
