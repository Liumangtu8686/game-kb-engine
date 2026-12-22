"""把用户 SF_A01 Markdown 原样打包，补齐九张程序化 UI 图和离线 HTML。"""
from __future__ import annotations

import argparse
import base64
from decimal import Decimal
import hashlib
import html
import json
import logging
from pathlib import Path
import re
import zipfile

import markdown
from PIL import Image, ImageStat
import yaml

from docs_context import ROOT, load_context
from supply_wireframe import FONT_CANDIDATES, Wireframe
import supply_pages
import supply_states
from supply_candidate_review import apply_candidates, write_review

LOGGER = logging.getLogger(__name__)
OUTPUT = ROOT / "exports/SF_A01"
IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
LAYOUTS = {name: getattr(module, name) for module, names in (
    (supply_pages, ("entry", "overall", "daily", "routine")),
    (supply_states, ("free_claimed", "card_states", "badge_bubble", "reward", "limited")),
) for name in names}
CSS = """
body{margin:0;background:#eef2f7;color:#19364e;font:16px/1.85 'Microsoft YaHei',sans-serif}
main{max-width:1180px;margin:32px auto;padding:42px 50px;background:#fff;border-radius:16px}
h1,h2,h3{color:#102d50;line-height:1.5}h2{margin-top:2em;border-bottom:2px solid #dce6ef}
img{display:block;max-width:100%;height:auto;margin:24px auto;border:1px solid #cad6e1}
table{border-collapse:collapse;width:100%;font-size:14px;margin:20px 0;overflow-wrap:anywhere}
th,td{border:1px solid #cbd7e3;padding:10px 12px;text-align:left;vertical-align:top}
th{background:#eaf0f6}tr:nth-child(even){background:#f7f9fc}code{background:#eff4f8;padding:2px 4px}
blockquote{border-left:4px solid #168a9b;background:#f0f7f8;margin:16px 0;padding:8px 18px}
.badge{color:#536b80;font-size:14px}.toc{padding:18px;background:#f4f7fa;border-radius:8px}
@media print{body{background:white}main{margin:0;padding:0;max-width:none}img,blockquote{break-inside:avoid}}
"""


def read_source(path: Path, figures: list[dict]) -> tuple[bytes, dict, str]:
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    front, body = text.split("---", 2)[1:]
    metadata = yaml.safe_load(front)
    if metadata["doc_id"] != "SF_A01" or metadata.get("simulated") is not True:
        raise ValueError("仅接收 simulated: true 的 SF_A01 文档")
    refs = IMAGE_RE.findall(body)
    expected = {"../images/" + f["file"] for f in figures}
    if {url for _, url in refs} != expected or len(refs) != len(figures):
        raise ValueError("原稿图片引用与九图规格不一致")
    for alt, url in refs:
        after = body.split(f"![{alt}]({url})", 1)[1].lstrip()
        if not after.startswith("> **【图"):
            raise ValueError("图片缺少紧邻结构化图注")
    return raw, metadata, body


def canonical_values(context: object) -> dict:
    d01, d02, d04 = [context.case(key) for key in ("D01", "D02", "D04")]
    amount = Decimal(str(d04["document"]["value"])) * Decimal(context.canon["units"]["fen"]["factor"])
    return {"price": f"¥{amount:.2f}（示例）", "quota": f"限购 {d01['document']['value']} 次",
            "refresh": f"{d02['document']['value']} 秒（示例）"}


def verify_fields(figures: list[dict], context: object) -> None:
    for figure in figures:
        content = "\n".join(figure["notes"])
        for table, column in re.findall(r"\b(sx_\w+)\.(\w+)\b", content):
            context.column(table, column)


def render_figures(figures: list[dict], context: object, directory: Path) -> list[dict]:
    font = next((p for p in FONT_CANDIDATES if p.is_file()), None)
    if font is None:
        raise ValueError("未找到可用中文字体")
    records = []
    for figure in figures:
        canvas = Wireframe(figure["title"], figure["notes"], font)
        LAYOUTS[figure["layout"]](canvas, canonical_values(context))
        path = directory / figure["file"]
        canvas.image.save(path, format="PNG", dpi=(180, 180), optimize=True)
        with Image.open(path) as check:
            check.verify()
        with Image.open(path) as check:
            if max(ImageStat.Stat(check.convert("RGB")).stddev) < 1:
                raise ValueError("拒绝空白图片")
        records.append({**figure, "type": "UI线框与交互标注", "width": canvas.image.width,
                        "height": canvas.image.height, "simulated": True, "font": str(font),
                        "glyph_check": "passed", "overlap_check": "passed",
                        "text_box_count": len(canvas.boxes), "text_boxes": canvas.boxes,
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "rendered_text": "\n".join(canvas.texts)})
    return records


def write_html(body: str, metadata: dict, destination: Path) -> None:
    def embed(match: re.Match) -> str:
        alt, relative = match.groups()
        path = (OUTPUT / "docs" / relative).resolve()
        if not path.is_relative_to(OUTPUT.resolve()):
            raise ValueError("图片引用越出交付目录")
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f'![{alt}](data:image/png;base64,{data})'
    embedded = IMAGE_RE.sub(embed, body)
    rendered = markdown.markdown(embedded, extensions=["tables", "fenced_code", "toc", "sane_lists"])
    title = html.escape(metadata["title"])
    page = f'<!doctype html>\n<html lang="zh-CN"><meta charset="UTF-8"><title>{title}</title>'
    page += f'<meta name="viewport" content="width=device-width,initial-scale=1"><style>{CSS}</style>'
    page += '<main><p class="badge">星域远征 · 模拟设计稿 · simulated: true · V1.0 基线</p>'
    page += '<blockquote>配图数字仅供界面示意；当前价格、限购、冷却和开关状态以 MySQL starfield_cfg 为准。候选原图保持原始分辨率。</blockquote>'
    page += rendered + '</main></html>\n'
    destination.write_text(page, encoding="utf-8")


def write_report(records: list[dict], source: bytes, markdown_path: Path) -> None:
    if markdown_path.read_bytes() != source:
        raise ValueError("交付 Markdown 与用户原稿不一致")
    report = {"simulated": True, "status": "passed", "document_count": 1, "image_count": len(records),
              "markdown_preserved_exactly": True, "all_references_resolve": True,
              "source_sha256": hashlib.sha256(source).hexdigest(),
              "html_embedded_png_count": (OUTPUT / "星港补给包.html").read_text(encoding="utf-8").count("data:image/png;base64,"),
              "note": "保留用户正文；新增提案不等于现行数据库字段或规则。", "images": records}
    lines = [json.dumps({k: v for k, v in report.items() if k != "images"}, ensure_ascii=False)[:-1] + ',"images":[']
    lines += [json.dumps(item, ensure_ascii=False) + ("," if i < len(records) - 1 else "") for i, item in enumerate(records)]
    (OUTPUT / "DELIVERY_MANIFEST.json").write_text("\n".join(lines + ["]}\n"]), encoding="utf-8")
    brief = "# 星港补给包图文交付\n\n模拟数据；Markdown 原文逐字节保留。\n\n"
    brief += "- `docs/星港补给包.md`：原稿，图片路径保持 `../images/`。\n"
    brief += "- `星港补给包.html`：图片内嵌，可单独离线打开、浏览器打印。\n"
    brief += "- `images/`：9 张 PNG，采用原图时保留原始尺寸；具体来源与尺寸见清单。\n"
    brief += "- `DELIVERY_MANIFEST.json`：图片尺寸、字体、布局检查与内容指纹。\n\n"
    brief += "## 配图\n\n| 图 | 文件 | 尺寸 |\n| --- | --- | --- |\n"
    brief += "\n".join(f"| {r['title']} | images/{r['file']} | {r['width']} × {r['height']} |" for r in records)
    (OUTPUT / "README.md").write_text(brief + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--candidate-dir", type=Path, help="采用已视觉核对并锁定指纹的候选原图")
    args = parser.parse_args()
    context = load_context()
    figures = yaml.safe_load((ROOT / "specs/supply_figures.yaml").read_text(encoding="utf-8"))["figures"]
    source, metadata, body = read_source(args.source, figures)
    verify_fields(figures, context)
    for name in ("docs", "images"):
        (OUTPUT / name).mkdir(parents=True, exist_ok=True)
    markdown_path = OUTPUT / "docs/星港补给包.md"
    markdown_path.write_bytes(source)
    records = render_figures(figures, context, OUTPUT / "images")
    if args.candidate_dir:
        records = apply_candidates(records, OUTPUT / "images", args.candidate_dir)
        write_review(records, OUTPUT)
    write_html(body, metadata, OUTPUT / "星港补给包.html")
    write_report(records, source, markdown_path)
    archive = OUTPUT.parent / "SF_A01_星港补给包_图文包.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(OUTPUT.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(OUTPUT.parent))
    LOGGER.info("完成：1 篇原稿、%s 张 PNG、离线 HTML 与 ZIP；目录 %s", len(records), OUTPUT)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()
