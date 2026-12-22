"""生成效果图来源、核验依据和用户可读交付索引。"""
from __future__ import annotations

import json
from pathlib import Path

from PIL import Image
import yaml

from docs_context import ROOT
from supply_evidence import evidence_note
from supply_png_metadata import clean_metadata

OUT = ROOT / "exports/SF_A01_game_document"
WORK = ROOT / ".work/SF_A01_build"
NOTES = {
    "entry": "黄色补给入口与免费礼盒红点、青色动态弹促入口。玩家名为甲（示例），余额、等级、战力、时间占位。入口流程为模拟设计。",
    "overall": "四分页、标题和货币条对应图2。特权解锁等级占位；分类、排序与分页行为为模拟设计，待实现评审。",
    "daily_page": "每日分类无现有配置事实依据，标记模拟设计；倒计时占位，未套用D02。曙环对象使用D04示例价，其他卡片价格占位。",
    "free_claimed": "未领红点与已领压暗绿勾对应图4；领取和刷新行为为模拟交互设计，不声称玩家领取状态已落库。",
    "card_states": "曙环礼包可购与售罄对应图5；价格为D04示例，奖励数量和折扣未确认。",
    "badge_bubble_slice": "挂件有无配置对应图6；D01限购与D04价格仅作曙环对象排版示例，折扣与赠送数量未确认。",
    "reward_popup": "四列奖励换行、数量占位、领取关闭对应图7；所示道具外观为概念素材，非已接入资源。",
    "routine_page": "候选原型存在叠压，已重做。曙环卡采用D01/D02/D04示例；其他卡片不套用同值，全部占位；组内推档为待确认提案。",
    "limited_popup": "弹窗关闭、切换箭头与数量条件对应图9；形态为模拟提案，价格仅借用D04排版示例，不能当成该形态的现行售价。",
}


def main() -> None:
    generation = json.loads((WORK / "generation_map.json").read_text(encoding="utf-8"))
    figures = yaml.safe_load((ROOT / "specs/supply_figures.yaml").read_text(encoding="utf-8"))["figures"]
    titles = {f["file"]: f["title"].replace("线框", "效果图") for f in figures}
    records = []
    for item in generation["images"]:
        path = OUT / "images" / item["file"]
        record = {**item, **clean_metadata(path), "title": titles[item["file"]],
                  "simulated": True, "kind": "原创模拟游戏界面效果图", "implementation": "design_pending",
                  "visual_review": "passed", "review_note": NOTES[item["key"]]}
        with Image.open(path) as image:
            record["width"], record["height"] = image.size
        records.append(record)
    manifest = {"simulated": True, "tool": generation["tool"], "common_prompt": generation["common_prompt"],
                "legacy_template_media_used": False, "images": records}
    lines = [json.dumps({k: v for k, v in manifest.items() if k != "images"}, ensure_ascii=False)[:-1] + ',"images":[']
    lines += [json.dumps(r, ensure_ascii=False) + ("," if i < len(records) - 1 else "") for i, r in enumerate(records)]
    (OUT / "IMAGE_PROVENANCE.json").write_text("\n".join(lines + ["]}\n"]), encoding="utf-8")
    review = "# 核验依据与配图说明\n\nsimulated: true\n\n" + evidence_note()
    review += "\n## 九图核对结果\n\n全部图为新制作的当前游戏效果图，Gemini候选仅作已核对布局参考。未嵌入旧模板截图，未采用旧头像、标志或姓名。\n\n"
    review += "| 图 | 最终 PNG | 尺寸 | 图文核对与事实状态 |\n| --- | --- | --- | --- |\n"
    for item in records:
        review += f"| {item['title']} | images/{item['file']} | {item['width']} × {item['height']} | {item['review_note']} |\n"
    review += "\n## 素材及元数据\n\n正式立绘、渠道标志、已授权图标包和客户端资源键未提供，均留作待补。场景、舰船和道具为新生成概念效果，不代表美术资产已接入。\n"
    review += "创建者、审核者、日期留空；仅有甲（示例）作为虚构玩家名。Word使用干净容器，只提取参考排版属性，不转移原内容、媒体、关系、批注或作者属性。\n"
    review += "PNG只移除文本、EXIF与生成历史等元数据，保留IDAT像素流并验证像素不变；Word和PDF清除人员及未知日期元数据。\n"
    review += "\n## 复核定位\n\n`CANON_TRUTH.yaml` 的 D01/D02/D04；`mysql/TABLE_MANIFEST.json` 的对应表字段；对应初始化SQL中的 `cfg_k=1`。仅核对离线种子，不连接实时数据库。\n"
    (OUT / "核验依据与配图说明.md").write_text(review, encoding="utf-8")
    readme = "# 星域远征：星港补给包图文稿\n\n模拟设计提案，非已实现功能说明。\n\n"
    readme += "- Word：`星域远征_星港补给包_策划设计.docx`。\n- PDF预览：`星港补给包_预览.pdf`。\n- HTML离线预览：`星港补给包_效果图预览.html`，九图内嵌。\n"
    readme += "- Markdown：`docs/星港补给包.md`，九处相对图片引用可独立解析。\n- 图片：`images/`，九张新效果图。\n- 核验说明：`核验依据与配图说明.md`。\n- 来源与规格：`IMAGE_PROVENANCE.json`。\n- 实际验证结果：`FINAL_VERIFICATION.json`。\n\n"
    readme += "每日、触发特惠、限时弹促及分页机制标为模拟设计/待确认。¥18.00仅为D04示例价；曙环同对象离线种子是¥23.00，当前实配仍须查MySQL。未知信息留空或--。\n"
    (OUT / "README.md").write_text(readme, encoding="utf-8")


if __name__ == "__main__":
    main()
