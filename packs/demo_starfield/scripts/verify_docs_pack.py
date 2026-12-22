"""增量复用的Wave文档/图像验证入口；--spec支持后续全量预算。"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import yaml

from docs_context import ROOT, KNOWLEDGE, load_context
from docs_validation import validate_document_set, require
from image_validation import validate_pngs
from docs_size_checks import validate_files

LOGGER=logging.getLogger(__name__)


def run(spec_path: Path | None = None) -> dict:
    context=load_context()
    if spec_path:
        spec=yaml.safe_load(spec_path.read_text(encoding="utf-8"))
        context.budget=spec["budget"]
        context.documents=spec["documents"]
    images=json.loads((KNOWLEDGE/"IMAGE_MANIFEST.json").read_text(encoding="utf-8"))["images"]
    # 仅把包含文档frontmatter的知识页纳入预算，技术报告放独立reports目录。
    paths=sorted(KNOWLEDGE.rglob("*.md"))
    report={"simulated":True,"wave":"1A" if spec_path is None else "custom","status":"passed"}
    report.update(validate_document_set(paths,context,images,KNOWLEDGE))
    report["images"]=validate_pngs(KNOWLEDGE,images,context.budget["min_images"])
    report["unique_png_count"]=len(images)
    report["diagram_types"]={}
    for image in images:
        key="数据表关系/版本演进" if image["type"].startswith("relation") else image["type_name"]
        report["diagram_types"][key]=report["diagram_types"].get(key,0)+1
    report.update(validate_files(ROOT))
    output=ROOT/"reports"
    output.mkdir(exist_ok=True)
    path=output/"WAVE1A_VERIFICATION.json"
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    require(len(path.read_text(encoding="utf-8").splitlines())<=800,"报告超过800行")
    return report


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec",type=Path,help="后续批次的合并规格与精确预算")
    args=parser.parse_args()
    report=run(args.spec)
    LOGGER.info(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=="__main__":
    logging.basicConfig(level=logging.INFO,format="%(message)s")
    main()
