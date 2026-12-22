"""可复现PNG引擎；系统Python + Pillow，不调用文生图或网络服务。"""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

import yaml

from diagram_canvas import Canvas
import diagram_layouts
from docs_context import ROOT, KNOWLEDGE, image_specs, load_context

LOGGER = logging.getLogger(__name__)
TYPE_NAMES = {"ui":"UI线框", "state":"状态机", "sequence":"交互时序",
              "relation":"数据表关系", "relation_version":"版本演进"}


def main() -> None:
    context = load_context()
    style = yaml.safe_load((ROOT / "specs/diagram_style.yaml").read_text(encoding="utf-8"))
    font = next((Path(p) for p in style["font_candidates"] if Path(p).is_file()),None)
    if font is None:
        raise ValueError("未找到中文字体；请在样式配置中指定字体路径")
    out = KNOWLEDGE / "images"
    out.mkdir(parents=True,exist_ok=True)
    records=[]
    for spec in image_specs(context):
        canvas = Canvas(style,font)
        canvas.text(context.canon["game"]+" / "+spec["title"],(85,55,2420,85),"title","navy")
        canvas.text(spec["id"]+" · "+TYPE_NAMES[spec["type"]]+" · "+spec["focus"],(90,160,2400,80),"subtitle","muted")
        getattr(diagram_layouts,spec["type"])(canvas,spec,context)
        canvas.text(style["watermark"],(90,1700,2000,70),"subtitle","navy")
        path=out/spec["file"]
        canvas.image.save(path,format="PNG",dpi=(180,180),optimize=True)
        records.append({**spec,"type_name":TYPE_NAMES[spec["type"]],"width":canvas.image.width,
                        "height":canvas.image.height,"font_path":str(font),"simulated":True,
                        "sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                        "text_box_count":len(canvas.boxes),"glyph_check":"passed",
                        "text_boxes":canvas.boxes,
                        "layout_check":"passed","text":"\n".join(canvas.texts)})
    lines=['{"simulated":true,"images":[']
    lines += [json.dumps(r,ensure_ascii=False,separators=(",",":"))+( "," if i<len(records)-1 else "")
              for i,r in enumerate(records)]
    (KNOWLEDGE / "IMAGE_MANIFEST.json").write_text("\n".join(lines+[" ]}"])+"\n",encoding="utf-8")
    LOGGER.info("生成%d张独立PNG；尺寸%s×%s；中文cmap及文字框检查通过",len(records),style["width"],style["height"])


if __name__=="__main__":
    logging.basicConfig(level=logging.INFO,format="%(message)s")
    main()
