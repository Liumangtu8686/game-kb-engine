"""仅按已完成视觉核对且锁定指纹的清单采用候选原图。"""
from __future__ import annotations

from collections import Counter
import hashlib
from pathlib import Path
import shutil

from PIL import Image
import yaml

from docs_context import ROOT


def apply_candidates(records: list[dict], image_dir: Path, candidates: Path) -> list[dict]:
    spec = yaml.safe_load((ROOT / "specs/supply_candidate_review.yaml").read_text(encoding="utf-8"))
    mapping = {item["file"]: item for item in spec["figures"]}
    if set(mapping) != {r["file"] for r in records}:
        raise ValueError("候选核对清单必须完整覆盖九图")
    backup = ROOT / "exports/SF_A01_generated/images"
    backup.mkdir(parents=True, exist_ok=True)
    updated = []
    for original in records:
        review = mapping[original["file"]]
        source = candidates / review["candidate"]
        fingerprint = hashlib.sha256(source.read_bytes()).hexdigest()
        if fingerprint != review["sha256"]:
            raise ValueError("候选图已变化，必须重新视觉核对：" + source.name)
        with Image.open(source) as check:
            if check.format != "PNG":
                raise ValueError("候选原图必须为有效PNG")
            check.verify()
        target = image_dir / original["file"]
        shutil.copyfile(target, backup / target.name)
        record = dict(original)
        record["candidate_review"] = review
        if review["decision"] == "adopt_original":
            shutil.copyfile(source, target)
            with Image.open(target) as image:
                record["width"], record["height"] = image.size
            for key in ("font", "text_box_count", "text_boxes", "rendered_text"):
                record.pop(key, None)
            record.update(source_kind="user_candidate_original", glyph_check="visual_review",
                          overlap_check="visual_review", sha256=fingerprint, original_bytes_preserved=True)
        elif review["decision"] == "retain_generated":
            record["source_kind"] = "generated_fallback"
        else:
            raise ValueError("未知候选选择策略")
        updated.append(record)
    return updated


def write_review(records: list[dict], output: Path) -> None:
    totals = Counter(r["source_kind"] for r in records)
    text = "# SF_A01 九图逐项核对\n\n模拟数据；按正文和紧邻图注查看全部九张候选原图。\n\n"
    text += f"采用原图 {totals['user_candidate_original']} 张；保留现有生成图 {totals['generated_fallback']} 张。\n\n"
    text += "候选原图保持原始字节和尺寸，不重绘、不放大；仅将交付文件名映射为 Markdown 引用名。\n"
    text += "余额、等级、折扣、奖励数量等画面数字仅为视觉占位，不作为配置实配依据。当前值以 MySQL 为准。\n"
    text += "原图仅写有“模拟原型”，未另加水印或修改像素。已逐张检查可读性；未声称对原图进行了字体或文字框自动检测。\n\n"
    text += "| 图 | 引用文件 | 候选源文件 | 结果 | 实际尺寸 | 核对结论 |\n| --- | --- | --- | --- | --- | --- |\n"
    for record in records:
        item = record["candidate_review"]
        result = "采用原图" if item["decision"] == "adopt_original" else "保留生成图"
        text += f"| {record['title']} | images/{record['file']} | {item['candidate']} | {result} | {record['width']} × {record['height']} | {item['reason']} |\n"
    text += "\n生成图备份位于同级 `SF_A01_generated/images/`，不混入最终九图压缩包。\n"
    (output / "IMAGE_REVIEW.md").write_text(text, encoding="utf-8")
