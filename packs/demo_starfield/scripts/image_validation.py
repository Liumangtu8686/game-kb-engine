"""独立检查PNG像素、尺寸、CRC、字体字形覆盖和文字框碰撞。"""
from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image, ImageStat

from docs_validation import require, validate_text_boxes
from font_coverage import font_codepoints


def validate_pngs(knowledge: Path, images: list, minimum: int) -> list:
    actual={p.name for p in (knowledge/"images").glob("*.png")}
    require(actual=={r["file"] for r in images},"PNG文件集合与图清单不一致")
    require(len(images)>=minimum,"独立PNG数不足")
    require(len({r["sha256"] for r in images})==len(images),"禁止用重复PNG充数")
    types={"relation" if r["type"]=="relation_version" else r["type"] for r in images}
    require(types=={"ui","state","sequence","relation"},"缺少四类研发图")
    fonts={path:font_codepoints(Path(path)) for path in {r["font_path"] for r in images}}
    records=[]
    for record in images:
        path=knowledge/"images"/record["file"]
        require(hashlib.sha256(path.read_bytes()).hexdigest()==record["sha256"],"PNG内容已偏离渲染清单")
        with Image.open(path) as image:
            require(image.format=="PNG","文件不是有效PNG")
            require(image.size==(record["width"],record["height"]),"图像尺寸与清单不符")
            require(image.width>=1600 and image.height>=1000,"研发图分辨率不足")
            image.verify()
        with Image.open(path) as image:
            require(max(ImageStat.Stat(image).stddev)>5,"空白或近似单色PNG")
        require(all(c.isspace() or ord(c) in fonts[record["font_path"]] for c in record["text"]),"存在缺字")
        require("星域远征 · 模拟研发图 · simulated" in record["text"],"缺少模拟水印")
        validate_text_boxes(record)
        records.append({"file":record["file"],"type":record["type_name"],"width":record["width"],
                        "height":record["height"],"passed":True})
    return records


