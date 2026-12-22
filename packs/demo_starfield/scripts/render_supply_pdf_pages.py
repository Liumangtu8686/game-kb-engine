"""内置运行时 PDFium 逐页渲染，并清除 PDF 人员和日期元数据。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".work/SF_A01_build"
PDF = ROOT / "exports/SF_A01_game_document/星港补给包_预览.pdf"


def render(iteration: str) -> None:
    reader = PdfReader(PDF)
    writer = PdfWriter(clone_from=reader)
    writer.metadata.clear()
    writer.add_metadata({"/Title": "星域远征 星港补给包", "/Author": "", "/Subject": "模拟设计提案；效果图非实际客户端截图"})
    if "/Metadata" in writer._root_object:
        del writer._root_object["/Metadata"]
    temporary = PDF.with_suffix(".clean.pdf")
    with temporary.open("wb") as handle:
        writer.write(handle)
    temporary.replace(PDF)
    out = WORK / ("word_pages_" + iteration)
    out.mkdir(parents=True, exist_ok=True)
    document = pdfium.PdfDocument(str(PDF))
    pages = []
    for index in range(len(document)):
        page = document[index]
        image = page.render(scale=2).to_pil()
        destination = out / f"page-{index + 1:02}.png"
        image.save(destination)
        text = page.get_textpage().get_text_range()
        pages.append({"page": index + 1, "file": str(destination.relative_to(ROOT)),
                      "width": image.width, "height": image.height, "text_chars": len(text), "text": text})
    report = {"simulated": True, "page_count": len(document), "engine": "WPS read-only export + PDFium",
              "pdf_personal_metadata": "cleared", "render_directory": str(out.relative_to(ROOT)), "pages": pages}
    (WORK / "word_render_check.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"page_count": len(document), "render_directory": str(out), "metadata": "cleared"}, ensure_ascii=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iteration", default="final")
    render(parser.parse_args().iteration)
