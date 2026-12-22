"""原生 Word 作者工具；只借用只读参考的排版属性，不导入正文、媒资或关系。"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "exports/SF_A01_game_document"
WORK = ROOT / ".work/SF_A01_build"


def use_reference_style(document: object, reference: object) -> None:
    for name in ("Normal", "Heading 1", "Heading 2", "List Paragraph"):
        source, target = reference.styles[name], document.styles[name]
        for tag in ("w:pPr", "w:rPr"):
            existing = target.element.find(qn(tag))
            if existing is not None:
                target.element.remove(existing)
            item = source.element.find(qn(tag))
            if item is not None:
                clone = deepcopy(item)
                for child in clone.xpath(".//w:numPr|.//w:rsid"):
                    child.getparent().remove(child)
                for shade in clone.xpath(".//w:shd"):
                    shade.getparent().remove(shade)
                target.element.append(clone)
    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "宋体")
    normal.font.size = Pt(10)
    normal.paragraph_format.space_after = Pt(5)
    normal.paragraph_format.line_spacing = 1.15
    for level in (1, 2):
        style = document.styles[f"Heading {level}"]
        style.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "宋体")
        style.paragraph_format.keep_with_next = True
        style.paragraph_format.space_before = Pt(10)
        style.paragraph_format.space_after = Pt(5)
        style.font.color.rgb = RGBColor.from_string("102D50")
    for attr in ("page_width", "page_height", "top_margin", "bottom_margin", "left_margin", "right_margin"):
        setattr(document.sections[0], attr, getattr(reference.sections[0], attr))
    footer = document.sections[0].footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("SF_A01  模拟设计提案  ")
    page = OxmlElement("w:fldSimple")
    page.set(qn("w:instr"), "PAGE")
    footer._p.append(page)


def add_metadata(document: object) -> None:
    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("星域远征  星港补给包")
    run.bold, run.font.size = True, Pt(16)
    document.add_paragraph("玩法与界面模拟设计提案（实现待确认，效果图非实际客户端截图）")
    table = document.add_table(rows=2, cols=4, style="Table Grid")
    values = (("创建者", "", "版本基线", "V1.0"), ("审核者", "", "编写日期", ""))
    for row, data in zip(table.rows, values):
        for cell, text in zip(row.cells, data):
            cell.text = text
    document.add_paragraph("人员称谓如需举例，仅使用甲、乙、丙、丁并标注“示例”；实际作者、审核者、日期未知，均留空。")
    document.add_paragraph("simulated: true；当前数值以 MySQL starfield_cfg 为准。图中价格、限购、刷新间隔为示例，未知资源数量以 -- 表示。")


def add_runs(paragraph: object, runs: list[dict]) -> None:
    for item in runs:
        run = paragraph.add_run(item["text"])
        run.bold = item.get("bold", False)
        if item.get("code"):
            run.font.name = "Consolas"
            run.font.size = Pt(8.5)


def add_table(document: object, block: dict) -> None:
    rows = block["rows"]
    table = document.add_table(rows=1, cols=len(rows[0]), style="Table Grid")
    for index, values in enumerate(rows):
        cells = table.rows[0].cells if index == 0 else table.add_row().cells
        row = table.rows[0] if index == 0 else table.rows[-1]
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for cell, content in zip(cells, values):
            cell.vertical_alignment = 0
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
            paragraph.paragraph_format.space_after = Pt(3)
            paragraph.paragraph_format.line_spacing = 1.05
            add_runs(paragraph, content)
            for run in paragraph.runs:
                run.font.size = Pt(8 if len(cells) > 4 else 8.5)
                if index == 0:
                    run.bold = True
            if index == 0:
                shade = OxmlElement("w:shd")
                shade.set(qn("w:fill"), "E8EDF2")
                cell._tc.get_or_add_tcPr().append(shade)
    header = OxmlElement("w:tblHeader")
    table.rows[0]._tr.get_or_add_trPr().append(header)
    document.add_paragraph().paragraph_format.space_after = Pt(2)


def add_figure(document: object, block: dict) -> None:
    from PIL import Image
    path = (OUT / "docs" / block["url"]).resolve()
    with Image.open(path) as image:
        ratio = image.width / image.height
    height = min(139, 146 / ratio)
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.keep_with_next = True
    run = paragraph.add_run()
    shape = run.add_picture(str(path), width=Mm(height * ratio), height=Mm(height))
    shape._inline.docPr.set("descr", block["alt"] + "，星域远征模拟效果图")
    shape._inline.docPr.set("name", path.name)
    caption = document.add_paragraph(block["alt"] + "（效果图，模拟数据）")
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption.paragraph_format.keep_with_next = True
    for item in caption.runs:
        item.font.size = Pt(9)


def add_block(document: object, block: dict) -> None:
    kind = block["kind"]
    if kind == "table":
        add_table(document, block)
        return
    if kind == "image":
        add_figure(document, block)
        return
    if kind == "h1":
        return
    if kind in ("h2", "h3", "h4", "h5"):
        level = min(2, int(kind[1]) - 1)
        paragraph = document.add_paragraph(block["text"], style=f"Heading {level}")
        if block["text"].startswith(("三、", "四、")):
            paragraph.paragraph_format.page_break_before = True
        return
    paragraph = document.add_paragraph()
    if kind == "li":
        paragraph.style = "List Bullet"
    if kind == "quote":
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        paragraph.paragraph_format.left_indent = Mm(3)
        paragraph.paragraph_format.space_after = Pt(6)
        paragraph.paragraph_format.keep_together = True
    add_runs(paragraph, block.get("runs", [{"text": block.get("text", "")}]))


def strip_personal_metadata(path: Path) -> None:
    from lxml import etree
    replacement = path.with_suffix(".sanitized.docx")
    with ZipFile(path) as source, ZipFile(replacement, "w", ZIP_DEFLATED) as target:
        for item in source.infolist():
            if item.filename.startswith("customXml/") or "thumbnail" in item.filename.lower() or "comments" in item.filename.lower():
                continue
            data = source.read(item.filename)
            if item.filename == "docProps/core.xml":
                root = etree.fromstring(data)
                for child in list(root):
                    if etree.QName(child).localname in {"creator", "lastModifiedBy", "created", "modified", "revision"}:
                        root.remove(child)
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            if item.filename.endswith(".rels") or item.filename == "[Content_Types].xml":
                root = etree.fromstring(data)
                for child in list(root):
                    target_path = child.get("Target", child.get("PartName", "")).lower()
                    if any(key in target_path for key in ("customxml/", "thumbnail", "comments")):
                        root.remove(child)
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            target.writestr(item, data)
    replacement.replace(path)


def main() -> None:
    payload = json.loads((WORK / "content.json").read_text(encoding="utf-8"))
    reference = Document(payload["reference_path"])
    document = Document()
    use_reference_style(document, reference)
    add_metadata(document)
    for block in payload["blocks"]:
        add_block(document, block)
    document.core_properties.title = "星域远征 星港补给包"
    document.core_properties.subject = "原创模拟玩法与界面设计"
    document.core_properties.author = ""
    document.core_properties.last_modified_by = ""
    document.core_properties.comments = ""
    document.core_properties.keywords = "simulated: true"
    destination = OUT / "星域远征_星港补给包_策划设计.docx"
    document.save(destination)
    strip_personal_metadata(destination)


if __name__ == "__main__":
    main()
