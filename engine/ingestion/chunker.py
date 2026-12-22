"""确定性 Markdown 文档解析与父子切分器（兼容 retrieval_mcp parent_chunks 契约）。"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re
from typing import Any

import yaml

from engine.ingestion.chunk_directives import (
    RE_ALL_CHUNK_DIRECTIVES,
    build_clean_search_text,
    extract_section_blocks,
    strip_uncaptioned_placeholders,
)
from engine.ingestion.config import (
    BLOCK_SEP,
    CHAPTER_PARENT_PREFIX,
    CHILD_ID_SEP,
    DEFAULT_CHUNK_MAX_CHARS,
    DEFAULT_CHUNK_MIN_CHARS,
    DEFAULT_CHUNK_TARGET_CHARS,
    DEFAULT_HASH_HEX_LEN,
    DEFAULT_MIN_PARENT_LINES,
    DEFAULT_MIN_TABLE_LINES,
    DEFAULT_TABLE_HEADER_LINES,
    DEFAULT_TAIL_MERGE_CHARS,
    DOC_PARENT_SUFFIX,
    HEADING_PATH_SEP,
    MAX_HEADING_LEVEL_PARSE,
    SECTION_PARENT_PREFIX,
)
from engine.ingestion.interfaces import BaseDocChunker
from engine.ingestion.schemas import (
    ChildChunkRecord,
    ChunkMappingRecord,
    DocumentRecord,
    DocumentStatus,
    ParentChunkRecord,
    ParsedDocumentBundle,
)

_RE_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_RE_HEADING = re.compile(rf"^(#{{1,{MAX_HEADING_LEVEL_PARSE}}})\s+(.+?)\s*$")
_FRONTMATTER_DELIM = "---"
_FRONTMATTER_ALT_END = "..."


@dataclass
class _AtomicUnit:
    level: int
    path: list[str]
    text: str
    section_id: str
    chapter_id: str
    is_ignored: bool = False
    merge_next: bool = False
    split_before: bool = False


def compute_content_hash(text: str, length: int = DEFAULT_HASH_HEX_LEN) -> str:
    """计算确定性 SHA-256 短哈希。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:length]


def _extract_frontmatter(raw_text: str) -> tuple[dict[str, Any], str]:
    lines = raw_text.splitlines()
    if not lines or lines[0].strip() != _FRONTMATTER_DELIM:
        return {}, raw_text
    for idx in range(1, len(lines)):
        if lines[idx].strip() in (_FRONTMATTER_DELIM, _FRONTMATTER_ALT_END):
            yaml_text = "\n".join(lines[1:idx])
            body_text = "\n".join(lines[idx + 1 :])
            try:
                parsed = yaml.safe_load(yaml_text)
            except yaml.YAMLError:
                return {}, raw_text
            meta = parsed if isinstance(parsed, dict) else {}
            return meta, body_text
    return {}, raw_text


def _update_fence_state(line: str, fence_char: str, fence_len: int) -> tuple[bool, str, int]:
    """检测代码围栏开关，返回 (是否围栏行, 更新后fence_char, 更新后fence_len)。"""
    fence_match = _RE_FENCE.match(line)
    if not fence_match:
        return False, fence_char, fence_len
    marker = fence_match.group(1)
    if not fence_char:
        return True, marker[0], len(marker)
    is_closing = (
        marker[0] == fence_char
        and len(marker) >= fence_len
        and not fence_match.group(2).strip()
    )
    if is_closing:
        return True, "", 0
    return True, fence_char, fence_len


def _split_by_headings_fence_aware(text: str) -> list[tuple[int, str, str]]:
    """按 1~3 级 Markdown 标题拆分节，跳过代码块内的 # 注释行。"""
    sections: list[tuple[int, str, str]] = []
    cur_level, cur_title, cur_lines = 0, None, []
    fence_char, fence_len = "", 0

    for line in text.splitlines():
        is_fence, fence_char, fence_len = _update_fence_state(line, fence_char, fence_len)
        if is_fence or fence_char:
            cur_lines.append(line)
            continue
        heading_match = _RE_HEADING.match(line)
        if heading_match:
            if cur_title is not None:
                sections.append((cur_level, cur_title, "\n".join(cur_lines)))
            cur_level = len(heading_match.group(1))
            cur_title = heading_match.group(2).strip()
            cur_lines = []
            continue
        cur_lines.append(line)

    if cur_title is not None:
        sections.append((cur_level, cur_title, "\n".join(cur_lines)))
    return sections


def _split_table(block: str, max_size: int) -> list[str]:
    """超长表格按行拆分并重复表头与分隔行。"""
    lines = block.splitlines()
    if len(lines) < DEFAULT_MIN_TABLE_LINES or not lines[0].strip().startswith("|"):
        return [block]
    header, rows = lines[:DEFAULT_TABLE_HEADER_LINES], lines[DEFAULT_TABLE_HEADER_LINES:]
    parts: list[str] = []
    cur = list(header)
    for row in rows:
        if len("\n".join(cur + [row])) > max_size and len(cur) > DEFAULT_TABLE_HEADER_LINES:
            parts.append("\n".join(cur))
            cur = list(header)
        cur.append(row)
    if len(cur) > DEFAULT_TABLE_HEADER_LINES:
        parts.append("\n".join(cur))
    return parts or [block]


def _seal_child_unit(cur: list[_AtomicUnit]) -> dict[str, Any]:
    body = BLOCK_SEP.join(u.text for u in cur)
    contrib: dict[str, int] = {}
    titles: list[str] = []
    for unit in cur:
        contrib[unit.section_id] = contrib.get(unit.section_id, 0) + len(unit.text)
        leaf_title = unit.path[-1] if unit.path else ""
        if leaf_title and leaf_title not in titles:
            titles.append(leaf_title)
    primary_parent = max(contrib, key=lambda key: contrib[key])
    prefix_path = cur[0].path[:-1] if cur[0].path else []
    return {
        "heading_path_parts": prefix_path + titles,
        "text": body,
        "parent_id": primary_parent,
        "chapter_id": cur[0].chapter_id,
        "section_ids": list(contrib.keys()),
        "is_ignored": all(u.is_ignored for u in cur),
        "split_before": cur[0].split_before,
    }


def _format_section_id(doc_id: str, chapter_id: str, section_no: int) -> str:
    if chapter_id:
        return f"{chapter_id}{SECTION_PARENT_PREFIX}{section_no}"
    return f"{doc_id}#{SECTION_PARENT_PREFIX}{section_no}"


def _clean_parent_body(text: str) -> str:
    return RE_ALL_CHUNK_DIRECTIVES.sub("", text).strip()


class MarkdownDocChunker(BaseDocChunker):
    """确定性 Markdown 父子切分器（支持 chunk:ignore / merge-next / split 与待看图补充剥离）。"""

    def __init__(
        self,
        target_chars: int = DEFAULT_CHUNK_TARGET_CHARS,
        max_chars: int = DEFAULT_CHUNK_MAX_CHARS,
        min_chars: int = DEFAULT_CHUNK_MIN_CHARS,
        tail_merge_chars: int = DEFAULT_TAIL_MERGE_CHARS,
    ) -> None:
        self._target = target_chars
        self._max_size = max_chars
        self._min_size = min_chars
        self._tail_merge = tail_merge_chars

    def parse(self, doc_id: str, rel_path: str, raw_text: str) -> ParsedDocumentBundle:
        normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
        frontmatter, body_text = _extract_frontmatter(normalized)
        version = str(frontmatter.get("version", "") or "")
        system_module = str(frontmatter.get("system_module", "") or "")
        doc_hash = compute_content_hash(normalized)
        _, uncaptioned_total = strip_uncaptioned_placeholders(body_text)
        doc_status = self._parse_doc_status(frontmatter)

        doc_record = DocumentRecord(
            doc_id=doc_id,
            rel_path=rel_path,
            doc_hash=doc_hash,
            status=doc_status,
            version=version,
            system_module=system_module,
            frontmatter=frontmatter,
            uncaptioned_image_count=uncaptioned_total,
        )

        parents_raw, units = self._build_parents_and_units(doc_id, body_text)
        parent_records = [
            ParentChunkRecord(
                parent_id=str(item["parent_id"]),
                doc_id=doc_id,
                level=int(item["level"]),
                heading_path=str(item["heading_path"]),
                content=str(item["text"]),
                char_len=len(str(item["text"])),
                content_hash=compute_content_hash(str(item["text"])),
                version=version,
                is_ignored=bool(item.get("is_ignored", False)),
                extra_meta={
                    "rel_path": rel_path,
                    "is_ignored": bool(item.get("is_ignored", False)),
                },
            )
            for item in parents_raw
            if len(str(item["text"]).splitlines()) >= DEFAULT_MIN_PARENT_LINES
        ]

        children_raw = self._pack_children(units)
        children_records, mappings = self._build_child_and_mapping_records(
            doc_id=doc_id,
            version=version,
            children_raw=children_raw,
        )
        return ParsedDocumentBundle(
            document=doc_record,
            parents=parent_records,
            children=children_records,
            mappings=mappings,
        )

    def _parse_doc_status(self, frontmatter: dict[str, Any]) -> DocumentStatus:
        raw_status = str(
            frontmatter.get("status", DocumentStatus.ACTIVE.value) or DocumentStatus.ACTIVE.value
        )
        try:
            return DocumentStatus(raw_status)
        except ValueError:
            return DocumentStatus.ACTIVE

    def _build_parents_and_units(
        self,
        doc_id: str,
        body_text: str,
    ) -> tuple[list[dict[str, Any]], list[_AtomicUnit]]:
        doc_parent: dict[str, Any] = {
            "parent_id": f"{doc_id}{DOC_PARENT_SUFFIX}",
            "level": 0,
            "heading_path": doc_id,
            "text": _clean_parent_body(body_text),
            "is_ignored": False,
        }
        parents: list[dict[str, Any]] = [doc_parent]
        units: list[_AtomicUnit] = []
        state: dict[str, Any] = {
            "path": [],
            "chapter_id": "",
            "chapter_no": 0,
            "section_no": 0,
            "chapter_parent": None,
        }

        for level, title, body in _split_by_headings_fence_aware(body_text):
            blocks, sec_ignored, sec_merge_next = extract_section_blocks(body, _update_fence_state)
            is_ignored = sec_ignored or (bool(blocks) and all(b.is_ignored for b in blocks))
            node_id = self._register_heading_parent(
                doc_id, level, title, body, is_ignored, doc_parent, parents, state
            )
            self._append_section_units(
                units, level, state["path"], blocks, node_id, state["chapter_id"], sec_merge_next
            )
        return parents, units

    def _register_heading_parent(
        self,
        doc_id: str,
        level: int,
        title: str,
        body: str,
        is_ignored: bool,
        doc_parent: dict[str, Any],
        parents: list[dict[str, Any]],
        state: dict[str, Any],
    ) -> str:
        clean_body = _clean_parent_body(body)
        if level == 1:
            state["path"] = [title]
            state["chapter_id"] = ""
            state["chapter_parent"] = None
            doc_parent["heading_path"] = title
            doc_parent["is_ignored"] = is_ignored
            return f"{doc_id}{DOC_PARENT_SUFFIX}"
        if level == 2:
            state["chapter_no"] += 1
            state["section_no"] = 0
            state["path"] = (state["path"][:1] or [doc_id]) + [title]
            state["chapter_id"] = f"{doc_id}{CHAPTER_PARENT_PREFIX}{state['chapter_no']}"
            chapter_parent = {
                "parent_id": state["chapter_id"],
                "level": 2,
                "heading_path": HEADING_PATH_SEP.join(state["path"]),
                "text": f"## {title}\n{clean_body}".strip(),
                "is_ignored": is_ignored,
            }
            state["chapter_parent"] = chapter_parent
            parents.append(chapter_parent)
            return str(state["chapter_id"])

        state["section_no"] += 1
        state["path"] = (state["path"][:2] or [doc_id]) + [title]
        node_id = _format_section_id(doc_id, state["chapter_id"], state["section_no"])
        section_text = f"### {title}\n{clean_body}".strip()
        parents.append(
            {
                "parent_id": node_id,
                "level": 3,
                "heading_path": HEADING_PATH_SEP.join(state["path"]),
                "text": section_text,
                "is_ignored": is_ignored,
            }
        )
        chapter_parent = state["chapter_parent"]
        if chapter_parent is not None and clean_body and not is_ignored:
            chapter_parent["text"] = f"{chapter_parent['text']}\n\n{section_text}"
        return node_id

    def _append_section_units(
        self,
        units: list[_AtomicUnit],
        level: int,
        path: list[str],
        blocks: list[Any],
        node_id: str,
        chapter_id: str,
        sec_merge_next: bool,
    ) -> None:
        if not blocks:
            if sec_merge_next and units:
                units[-1].merge_next = True
            return
        for block in blocks:
            parts = _split_table(block.text, self._max_size)
            for part_idx, part in enumerate(parts):
                units.append(
                    _AtomicUnit(
                        level=level,
                        path=list(path),
                        text=part,
                        section_id=node_id,
                        chapter_id=chapter_id,
                        is_ignored=block.is_ignored,
                        merge_next=block.merge_next and part_idx == len(parts) - 1,
                        split_before=block.split_before and part_idx == 0,
                    )
                )

    def _should_seal_before(self, cur: list[_AtomicUnit], unit: _AtomicUnit) -> bool:
        if not cur:
            return False
        if cur[-1].is_ignored != unit.is_ignored:
            return True
        if unit.split_before:
            return True
        if cur[-1].merge_next:
            return False
        cur_len = len(BLOCK_SEP.join(u.text for u in cur)) + len(BLOCK_SEP)
        if unit.level <= 2 and cur_len >= self._min_size:
            return True
        return cur_len + len(unit.text) > self._max_size

    def _pack_children(self, units: list[_AtomicUnit]) -> list[dict[str, Any]]:
        children: list[dict[str, Any]] = []
        cur: list[_AtomicUnit] = []
        sep_len = len(BLOCK_SEP)

        for unit in units:
            if self._should_seal_before(cur, unit):
                children.append(_seal_child_unit(cur))
                cur = []
            cur.append(unit)
            if unit.merge_next:
                continue
            if len(BLOCK_SEP.join(u.text for u in cur)) + sep_len >= self._target:
                children.append(_seal_child_unit(cur))
                cur = []

        if cur:
            children.append(_seal_child_unit(cur))
        return self._tail_merge_children(children)

    def _tail_merge_children(self, children: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if len(children) < 2 or len(str(children[-1]["text"])) >= self._tail_merge:
            return children
        last, prev = children[-1], children[-2]
        if last.get("split_before") or last.get("is_ignored") != prev.get("is_ignored"):
            return children
        children.pop()
        prev["text"] = f"{prev['text']}{BLOCK_SEP}{last['text']}"
        for sec_id in last["section_ids"]:
            if sec_id not in prev["section_ids"]:
                prev["section_ids"].append(sec_id)
        for title in last["heading_path_parts"]:
            if title not in prev["heading_path_parts"]:
                prev["heading_path_parts"].append(title)
        return children

    def _build_child_and_mapping_records(
        self,
        doc_id: str,
        version: str,
        children_raw: list[dict[str, Any]],
    ) -> tuple[list[ChildChunkRecord], list[ChunkMappingRecord]]:
        children: list[ChildChunkRecord] = []
        mappings: list[ChunkMappingRecord] = []
        for idx, item in enumerate(children_raw):
            child_id = f"{doc_id}{CHILD_ID_SEP}{idx}"
            content = str(item["text"])
            c_hash = compute_content_hash(content)
            heading_path = HEADING_PATH_SEP.join(item["heading_path_parts"]) or doc_id
            parent_id = str(item["parent_id"])
            chapter_id = str(item["chapter_id"])
            section_ids = list(item["section_ids"])
            is_ignored = bool(item.get("is_ignored", False))
            _, uncaptioned_count = strip_uncaptioned_placeholders(content)
            cleaned_search = build_clean_search_text(content)

            children.append(
                ChildChunkRecord(
                    child_id=child_id,
                    parent_id=parent_id,
                    doc_id=doc_id,
                    chunk_index=idx,
                    heading_path=heading_path,
                    content=content,
                    char_len=len(content),
                    content_hash=c_hash,
                    version=version,
                    chapter_id=chapter_id,
                    section_ids=section_ids,
                    search_text=cleaned_search,
                    is_ignored=is_ignored,
                    uncaptioned_image_count=uncaptioned_count,
                )
            )
            mappings.append(
                ChunkMappingRecord(
                    child_id=child_id,
                    parent_id=parent_id,
                    doc_id=doc_id,
                    chunk_index=idx,
                    content_hash=c_hash,
                    version=version,
                    extra_meta={
                        "heading_path": heading_path,
                        "chapter_id": chapter_id,
                        "section_ids": section_ids,
                        "char_len": len(content),
                        "is_ignored": is_ignored,
                    },
                )
            )
        return children, mappings
