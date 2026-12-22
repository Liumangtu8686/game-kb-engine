"""模块化 .docx 确定性清洗引擎（复用 docx_clean 核心逻辑并满足工程复杂度红线）。"""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

from engine.ingestion.config import UI_SCREENSHOT_EXAMPLE_NOTICE, UNCAPTIONED_MARKER

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_V = "{urn:schemas-microsoft-com:vml}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_RE_PLACEHOLDER = re.compile(r"\{[^}]{0,20}\}|TBD|待补充")
_RE_IMG_LINK = re.compile(r"!\[[^\]]*\]\((images/[^)]+)\)")
_RE_FAKE_H2 = re.compile(r"^(设计目的|方案简述|具体设计|功能概述|系统概述)")


def _clean_text(text: str) -> str:
    cleaned = text.replace("\u3000", " ").replace("\xa0", " ")
    return re.sub(r"[ \t]+", " ", cleaned).strip()


def _heading_level(style_id: str | None, styles: dict[str, str]) -> int | None:
    name = styles.get(style_id or "", style_id or "")
    for pat in (r"[Hh]eading\s*(\d+)", r"标题\s*(\d+)"):
        match = re.search(pat, name) or re.search(pat, style_id or "")
        if match:
            return int(match.group(1))
    if re.search(r"[Tt]itle|标题$", name):
        return 1
    return None


class HeadingNormalizer:
    """修复标题跳级（如 H1 -> H4 归一为 H1 -> H2）。"""

    def __init__(self) -> None:
        self.stack: list[tuple[int, int]] = []
        self.fixes: list[dict[str, Any]] = []

    def normalize(self, raw: int, title: str) -> int:
        while self.stack and self.stack[-1][0] > raw:
            self.stack.pop()
        if self.stack and self.stack[-1][0] == raw:
            level = self.stack[-1][1]
        else:
            level = (self.stack[-1][1] + 1) if self.stack else 1
            self.stack.append((raw, level))
        level = min(level, 6)
        if level != raw:
            self.fixes.append({"title": title, "raw": raw, "normalized": level})
        return level


def _iter_effective(elem: ET.Element) -> Any:
    for child in elem:
        if child.tag == _MC + "AlternateContent":
            choice = child.find(_MC + "Choice")
            branch = choice if choice is not None else child.find(_MC + "Fallback")
            if branch is not None:
                yield from _iter_effective(branch)
        else:
            yield child


def _para_text(para: ET.Element) -> str:
    parts: list[str] = []
    _walk_para_text(para, parts)
    return "".join(parts)


def _walk_para_text(node: ET.Element, parts: list[str]) -> None:
    for child in _iter_effective(node):
        if child.tag in (_W + "txbxContent", _W + "del"):
            continue
        if child.tag == _W + "t" and child.text:
            parts.append(child.text)
            continue
        if child.tag == _W + "tab":
            parts.append("\t")
            continue
        if child.tag in (_W + "br", _W + "cr"):
            parts.append(" ")
            continue
        _walk_para_text(child, parts)


def _para_images(elem: ET.Element) -> list[str]:
    rids: list[str] = []
    _walk_para_images(elem, rids)
    return rids


def _walk_para_images(node: ET.Element, rids: list[str]) -> None:
    for child in _iter_effective(node):
        if child.tag == _W + "txbxContent":
            continue
        if child.tag == _A + "blip":
            rid = child.get(_R + "embed") or child.get(_R + "link")
            if rid:
                rids.append(rid)
            continue
        if child.tag == _V + "imagedata":
            rid = child.get(_R + "id") or child.get(_R + "pict")
            if rid:
                rids.append(rid)
            continue
        _walk_para_images(child, rids)


def _extract_textboxes(node: ET.Element) -> list[ET.Element]:
    boxes: list[ET.Element] = []
    _walk_textboxes(node, boxes)
    return boxes


def _walk_textboxes(curr: ET.Element, boxes: list[ET.Element]) -> None:
    for child in _iter_effective(curr):
        if child.tag == _W + "txbxContent":
            boxes.append(child)
        else:
            _walk_textboxes(child, boxes)


def _parse_tc_cell(tc: ET.Element, col_idx: int, prev_row: list[str]) -> tuple[str, int]:
    txt = _clean_text(" ".join(_para_text(p) for p in tc.findall(_W + "p")))
    tc_pr = tc.find(_W + "tcPr")
    span, vmerge = 1, None
    if tc_pr is not None:
        gs = tc_pr.find(_W + "gridSpan")
        val = gs.get(_W + "val") if gs is not None else None
        if val and val.isdigit():
            span = max(1, int(val))
        vmerge = tc_pr.find(_W + "vMerge")
    if vmerge is not None and vmerge.get(_W + "val") != "restart" and not txt:
        if col_idx < len(prev_row):
            txt = prev_row[col_idx]
    return txt.replace("|", "\\|").replace("\n", " "), span


def _table_md(tbl: ET.Element) -> str:
    rows: list[list[str]] = []
    prev_row: list[str] = []
    for tr in tbl.findall(_W + "tr"):
        cells: list[str] = []
        col_idx = 0
        for tc in tr.findall(_W + "tc"):
            safe_txt, span = _parse_tc_cell(tc, col_idx, prev_row)
            cells.extend([safe_txt] * span)
            col_idx += span
        if any(cells):
            rows.append(cells)
            prev_row = cells
    return _format_md_table(rows)


def _format_md_table(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    padded = [r + [""] * (width - len(r)) for r in rows]
    if len(padded) == 1 and width == 1:
        return "> " + padded[0][0]
    out = [
        "| " + " | ".join(padded[0]) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]
    out += ["| " + " | ".join(r) + " |" for r in padded[1:]]
    return "\n".join(out)


class _DocxConvertSession:
    def __init__(self, zf: zipfile.ZipFile, names: set[str], rels: dict[str, str], styles: dict[str, str], out_dir: Path, stem: str) -> None:
        self.zf = zf
        self.names = names
        self.rels = rels
        self.styles = styles
        self.img_dir = out_dir / "images"
        self.blocks: list[str] = []
        self.used_media: list[str] = []
        self.extracted: dict[str, str] = {}
        self.norm = HeadingNormalizer()
        self.cur_heading = stem
        self.has_h1 = False
        self.stats = {"paragraphs": 0, "tables": 0, "headings": 0}

    def emit_image(self, rid: str) -> str:
        target = self.rels.get(rid, "").lstrip("/")
        if target.startswith("../"):
            target = target[3:]
        member = target if target.startswith("word/") else f"word/{target}"
        if member not in self.names:
            return f"<!-- 图片引用失效: {target} -->"
        data = self.zf.read(member)
        digest = hashlib.sha256(data).hexdigest()
        self.used_media.append(member)
        if digest in self.extracted:
            name = self.extracted[digest]
        else:
            self.img_dir.mkdir(exist_ok=True)
            name = Path(member).name
            (self.img_dir / name).write_bytes(data)
            self.extracted[digest] = name
        alt = f"{self.cur_heading}示意图（{UI_SCREENSHOT_EXAMPLE_NOTICE}）"
        return (
            f"![{alt}](images/{name})\n\n"
            f"> 图示说明（界面示意图，{UI_SCREENSHOT_EXAMPLE_NOTICE}）：{UNCAPTIONED_MARKER}——{name}"
        )

    def process_container(self, container: ET.Element) -> None:
        for child in _iter_effective(container):
            if child.tag == _W + "p":
                self._handle_paragraph(child)
            elif child.tag == _W + "tbl":
                self._handle_table(child)

    def _handle_paragraph(self, child: ET.Element) -> None:
        self.stats["paragraphs"] += 1
        p_pr = child.find(_W + "pPr")
        p_style = p_pr.find(_W + "pStyle") if p_pr is not None else None
        style_id = p_style.get(_W + "val") if p_style is not None else None
        text = _clean_text(_para_text(child))
        raw = _heading_level(style_id, self.styles)
        if raw and text:
            level = self.norm.normalize(raw, text)
            self.has_h1 = self.has_h1 or level == 1
            self.cur_heading = text
            self.stats["headings"] += 1
            self.blocks.append("#" * level + " " + text)
        elif text:
            num_pr = p_pr.find(_W + "numPr") if p_pr is not None else None
            self.blocks.append(("- " + text) if num_pr is not None else text)
        for rid in _para_images(child):
            self.blocks.append(self.emit_image(rid))
        for txbx in _extract_textboxes(child):
            self.process_container(txbx)

    def _handle_table(self, child: ET.Element) -> None:
        self.stats["tables"] += 1
        md = _table_md(child)
        if md:
            self.blocks.append(md)
        for rid in _para_images(child):
            self.blocks.append(self.emit_image(rid))
        for txbx in _extract_textboxes(child):
            self.process_container(txbx)


def _read_styles_and_rels(zf: zipfile.ZipFile, names: set[str]) -> tuple[dict[str, str], dict[str, str]]:
    styles: dict[str, str] = {}
    if "word/styles.xml" in names:
        for st in ET.fromstring(zf.read("word/styles.xml")).iter(_W + "style"):
            n = st.find(_W + "name")
            styles[str(st.get(_W + "styleId") or "")] = str(n.get(_W + "val") or "") if n is not None else ""
    rels: dict[str, str] = {}
    rel_path = "word/_rels/document.xml.rels"
    if rel_path in names:
        for rel in ET.fromstring(zf.read(rel_path)):
            rels[str(rel.get("Id") or "")] = str(rel.get("Target") or "")
    return styles, rels


def _convert_zip_docx(path: Path, out_dir: Path) -> tuple[list[str], dict[str, Any]]:
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        doc = ET.fromstring(zf.read("word/document.xml"))
        styles, rels = _read_styles_and_rels(zf, names)
        media = [n for n in names if n.startswith("word/media/")]
        out_dir.mkdir(parents=True, exist_ok=True)
        sess = _DocxConvertSession(zf, names, rels, styles, out_dir, path.stem)
        body = doc.find(_W + "body")
        if body is not None:
            sess.process_container(body)
        if not sess.has_h1:
            sess.blocks.insert(0, f"# {path.stem}")
        orphans = [m for m in media if m not in sess.used_media]
        return sess.blocks, {
            **sess.stats,
            "media_total": len(media),
            "images_extracted": len(sess.extracted),
            "orphan_media_removed": orphans,
            "heading_fixes": sess.norm.fixes,
        }


def _decode_text_bytes(raw_bytes: bytes) -> str:
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw_bytes.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")


def _convert_fake_docx_text(path: Path) -> tuple[list[str], dict[str, Any]]:
    content = _decode_text_bytes(path.read_bytes())
    lines = content.splitlines()
    blocks: list[str] = []
    table: list[list[str]] = []
    n_tables = 0

    for idx, line in enumerate(lines):
        stripped_r = line.rstrip()
        if "\t" in stripped_r and stripped_r.strip():
            table.append([_clean_text(c) for c in stripped_r.split("\t")])
            continue
        if table:
            blocks.append(_format_md_table(table))
            table.clear()
            n_tables += 1
        text = _clean_text(stripped_r)
        if not text:
            continue
        if idx == 0 or (not blocks and len(text) <= 40):
            blocks.append("# " + text)
        elif _RE_FAKE_H2.match(text):
            blocks.append("## " + text)
        else:
            blocks.append(text)
    if table:
        blocks.append(_format_md_table(table))
        n_tables += 1
    return blocks, {
        "paragraphs": len(lines),
        "tables": n_tables,
        "headings": 1,
        "media_total": 0,
        "images_extracted": 0,
        "orphan_media_removed": [],
        "heading_fixes": [],
        "fake_docx_text": True,
    }


def convert_docx_to_markdown(docx_path: Path, out_dir: Path, md_filename: str | None = None) -> tuple[Path, str, dict[str, Any]]:
    """将 .docx 清洗转换为 Markdown 并提取正文引用图片至 out_dir/images/。"""
    digest = hashlib.sha256(docx_path.read_bytes()).hexdigest()
    if zipfile.is_zipfile(docx_path):
        blocks, report = _convert_zip_docx(docx_path, out_dir)
    else:
        blocks, report = _convert_fake_docx_text(docx_path)
        out_dir.mkdir(parents=True, exist_ok=True)
    md = "\n\n".join(b for b in blocks if b.strip()) + "\n"
    out_name = md_filename or (docx_path.stem + ".md")
    md_path = out_dir / out_name
    md_path.write_text(md, encoding="utf-8")
    missing = [m for m in _RE_IMG_LINK.findall(md) if not (out_dir / m).exists()]
    report.update(
        {
            "source": str(docx_path),
            "sha256": digest,
            "output": str(md_path),
            "chars": len(md),
            "missing_image_links": missing,
            "placeholders": sorted(set(_RE_PLACEHOLDER.findall(md))),
        }
    )
    return md_path, md, report
