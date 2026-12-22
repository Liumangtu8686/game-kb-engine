"""Markdown Frontmatter、配图图注补丁与切块指令注入纯函数（无副作用）。"""
from __future__ import annotations

import re
from typing import Any

import yaml

from engine.config import CHUNK_DIRECTIVE_IGNORE, CHUNK_DIRECTIVE_MERGE_NEXT, CHUNK_DIRECTIVE_SPLIT, UNCAPTIONED_MARKER
from apps.workbench.ingestion_workbench.schemas import ImagePatchItem

_FRONTMATTER_DELIM = "---"
_FRONTMATTER_ALT_END = "..."
_HEADING_PATH_SEP = " > "
_BLOCK_SEP = "\n\n"
_MAX_HEADING_LEVEL = 3
_RE_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_RE_HEADING = re.compile(rf"^(#{{1,{_MAX_HEADING_LEVEL}}})\s+(.+?)\s*$")
_RE_MD_IMAGE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")


def extract_frontmatter(raw_text: str) -> tuple[dict[str, Any], str]:
    """解析 YAML Frontmatter，返回 (metadata_dict, 正文)。"""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.splitlines()
    if not lines or lines[0].strip() != _FRONTMATTER_DELIM:
        return {}, normalized
    for idx in range(1, len(lines)):
        if lines[idx].strip() in (_FRONTMATTER_DELIM, _FRONTMATTER_ALT_END):
            yaml_text = "\n".join(lines[1:idx])
            body_text = "\n".join(lines[idx + 1 :])
            try:
                parsed = yaml.safe_load(yaml_text)
            except yaml.YAMLError:
                return {}, normalized
            return (parsed if isinstance(parsed, dict) else {}), body_text
    return {}, normalized


def upsert_frontmatter(raw_text: str, updates: dict[str, Any]) -> str:
    """无损合并更新 YAML Frontmatter 字段并输出完整 Markdown。"""
    meta, body = extract_frontmatter(raw_text)
    merged = {**meta}
    for key, val in updates.items():
        if val is not None and val != "":
            merged[key] = val
    if not merged:
        return body
    dumped = yaml.safe_dump(merged, allow_unicode=True, sort_keys=False).strip()
    clean_body = body.lstrip("\n")
    return f"{_FRONTMATTER_DELIM}\n{dumped}\n{_FRONTMATTER_DELIM}\n\n{clean_body}"


def step_fence(line: str, fence_char: str, fence_len: int) -> tuple[bool, str, int]:
    """跟踪 Markdown 代码围栏开闭状态。"""
    match = _RE_FENCE.match(line)
    if not match:
        return False, fence_char, fence_len
    marker = match.group(1)
    if not fence_char:
        return True, marker[0], len(marker)
    is_closing = marker[0] == fence_char and len(marker) >= fence_len and not match.group(2).strip()
    return (True, "", 0) if is_closing else (True, fence_char, fence_len)


def split_headings_fence_aware(body_text: str) -> list[tuple[int, str, str]]:
    """按 1~3 级 Markdown 标题拆分节（跳过代码块内部 # 注释）。"""
    sections: list[tuple[int, str, str]] = []
    cur_level, cur_title, cur_lines = 0, "", []
    fence_char, fence_len = "", 0

    for line in body_text.splitlines():
        is_fence, fence_char, fence_len = step_fence(line, fence_char, fence_len)
        if is_fence or fence_char:
            cur_lines.append(line)
            continue
        heading_match = _RE_HEADING.match(line)
        if heading_match:
            if cur_title or "".join(cur_lines).strip():
                sections.append((cur_level, cur_title, "\n".join(cur_lines)))
            cur_level = len(heading_match.group(1))
            cur_title = heading_match.group(2).strip()
            cur_lines = []
            continue
        cur_lines.append(line)

    if cur_title or "".join(cur_lines).strip():
        sections.append((cur_level, cur_title, "\n".join(cur_lines)))
    return sections


def resolve_heading_path(
    level: int,
    title: str,
    doc_id: str,
    path_stack: list[str],
) -> tuple[list[str], list[str]]:
    """根据标题层级推进并返回当前 heading_path 片段列表。"""
    if level == 0:
        return [doc_id], path_stack
    if level == 1:
        updated = [title]
        return list(updated), updated
    if level == 2:
        updated = (path_stack[:1] or [doc_id]) + [title]
        return list(updated), updated
    updated = (path_stack[:2] or [doc_id]) + [title]
    return list(updated), updated


def strip_directives(text: str) -> tuple[str, bool, bool, bool]:
    """提取并剥离节内 ignore / merge-next / split 指令。"""
    has_ignore = CHUNK_DIRECTIVE_IGNORE in text
    has_merge_next = CHUNK_DIRECTIVE_MERGE_NEXT in text
    has_split = CHUNK_DIRECTIVE_SPLIT in text
    cleaned = text.replace(CHUNK_DIRECTIVE_IGNORE, "").replace(CHUNK_DIRECTIVE_MERGE_NEXT, "")
    return cleaned.strip(), has_ignore, has_merge_next, has_split


def extract_image_patches_from_markdown(raw_text: str, draft_id: str = "") -> list[ImagePatchItem]:
    """扫描 Markdown 中的图片引用及紧邻图注行，生成可编辑图注条目。"""
    lines = raw_text.splitlines()
    items: list[ImagePatchItem] = []
    seen: set[str] = set()

    for idx, line in enumerate(lines):
        match = _RE_MD_IMAGE.search(line)
        if not match:
            continue
        alt_text, img_path = match.group(1).strip(), match.group(2).strip()
        if not img_path or img_path in seen:
            continue
        seen.add(img_path)
        caption = ""
        if idx + 1 < len(lines) and lines[idx + 1].lstrip().startswith(">"):
            caption = lines[idx + 1].lstrip()[1:].strip()
        uncaptioned = UNCAPTIONED_MARKER in alt_text or UNCAPTIONED_MARKER in caption or not (alt_text or caption)
        clean_rel = img_path.lstrip("./")
        asset_url = f"/api/ingestion/drafts/{draft_id}/assets/{clean_rel}" if draft_id else ""
        items.append(
            ImagePatchItem(
                image=img_path,
                alt=alt_text,
                caption=caption,
                uncaptioned=uncaptioned,
                asset_url=asset_url,
            )
        )
    return items


def apply_image_patches_to_markdown(raw_text: str, patches: list[ImagePatchItem]) -> str:
    """将编辑后的图注与 alt 写回 Markdown 文本（确定性幂等替换）。"""
    if not patches:
        return raw_text
    patch_map = {p.image.lstrip("./"): p for p in patches}
    lines = raw_text.splitlines()
    out: list[str] = []
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        match = _RE_MD_IMAGE.search(line)
        if not match:
            out.append(line)
            idx += 1
            continue
        raw_path = match.group(2).strip()
        patch = patch_map.get(raw_path.lstrip("./")) or patch_map.get(raw_path)
        if not patch:
            out.append(line)
            idx += 1
            continue
        new_alt = patch.alt or match.group(1).strip() or "配图说明"
        out.append(line[: match.start()] + f"![{new_alt}]({raw_path})" + line[match.end() :])
        next_is_quote = idx + 1 < len(lines) and lines[idx + 1].lstrip().startswith(">")
        if patch.caption.strip():
            out.append(f"> {patch.caption.strip()}")
            if next_is_quote:
                idx += 1
        idx += 1
    return "\n".join(out)


def _inject_section_directives(sec_body: str, directives: list[str]) -> str:
    clean_sec, _, _, _ = strip_directives(sec_body)
    allowed = [d.strip() for d in directives if d.strip() in {"ignore", "merge-next", "split"}]
    prefix_tokens = [f"<!-- chunk:{d} -->" for d in allowed if d != "split"]
    if "split" in allowed and clean_sec:
        blocks = [b for b in clean_sec.split(_BLOCK_SEP) if b.strip()]
        if len(blocks) >= 2:
            mid = len(blocks) // 2
            clean_sec = _BLOCK_SEP.join([*blocks[:mid], CHUNK_DIRECTIVE_SPLIT, *blocks[mid:]])
        else:
            lines = clean_sec.splitlines()
            mid = max(1, len(lines) // 2)
            clean_sec = "\n".join([*lines[:mid], "", CHUNK_DIRECTIVE_SPLIT, "", *lines[mid:]])
    return "\n".join(part for part in (*prefix_tokens, clean_sec) if part)


def apply_heading_directives(raw_text: str, directives_by_heading: dict[str, list[str]]) -> str:
    """按 heading_path 将 chunk 指令（ignore/merge-next/split）注入 Markdown 对应节。"""
    if not directives_by_heading:
        return raw_text
    meta, body = extract_frontmatter(raw_text)
    sections = split_headings_fence_aware(body)
    if not sections:
        return raw_text
    rebuilt: list[str] = []
    path_stack: list[str] = []
    for level, title, sec_body in sections:
        path, path_stack = resolve_heading_path(level, title, title, path_stack)
        heading_path = _HEADING_PATH_SEP.join(path) if path else title
        has_key = heading_path in directives_by_heading or title in directives_by_heading
        directives = directives_by_heading.get(heading_path) or directives_by_heading.get(title) or []
        body_with_dir = _inject_section_directives(sec_body, directives) if has_key else sec_body.strip()
        heading_line = f"{'#' * level} {title}" if level > 0 and title else ""
        rebuilt.append("\n".join(part for part in (heading_line, body_with_dir) if part))
    new_body = _BLOCK_SEP.join(rebuilt)
    return upsert_frontmatter(new_body, meta) if meta else new_body
