"""依据现有模拟真值及离线种子，区分提案与已声明配置；不宣称实时库值。"""
from __future__ import annotations

import json
from pathlib import Path

from docs_context import ROOT, load_context


def evidence_note() -> str:
    context = load_context()
    lines = ["## 核验口径：配置依据、模拟设计与待确认", "",
             "现有 `knowledge/a/SF_A01.md` 未定义“每日补给”或“限时弹促”的分类。五类分页来自用户本次提供的 Markdown，均作为本次模拟设计建议，尚未验证运行时代码或客户端实现。正文后续的规则、按钮、协议及流程均应按拟定设计阅读。", "",
             "`CANON_TRUTH.yaml` 的 `domains.A.features` 声明星港直售、轮换货架、购买配额、航商特权、订阅与兑换；这些功能名称不等于本次提出的五类分页已落地。", "",
             "| 分类或参数 | 可核对依据 | 本稿状态 |", "| --- | --- | --- |",
             "| 每日补给 | 本次用户 Markdown；既有 SF_A01 无该分类定义 | 模拟设计 / 待确认；每日周期与免费礼盒也不是既成事实 |",
             "| 周期补给 | CANON 的轮换货架；清单 `sx_cm_shelf.rf_s` | 配置存在周期字段；分页、分组推档及重置交互为模拟设计 / 待确认 |",
             "| 航商特权 | CANON 的航商特权；`sx_cm_vip`、`sx_cm_vipfx`、`sx_cm_pass` | 存在概念与配置表；分页及解锁等级为模拟设计 / 待确认 |",
             "| 触发特惠 | 本次用户 Markdown；`sx_cm_offer.need_s` 可表达条件 | 条件字段不证明已实现触发分页；模拟设计 / 待确认 |",
             "| 限时弹促 | `sx_cm_offer.begin_ts` / `close_ts` 表达销售窗口 | 窗口字段不证明弹窗与入口已实现；模拟设计 / 待确认 |"]
    for key in ("D04", "D01", "D02"):
        case = context.case(key)
        doc, db = case["document"], case["database"]
        unit = context.canon["units"][doc["unit"]]["symbol"].replace("次或个", "次")
        display = "¥18.00 = 1800 分 × 0.01 元/分" if key == "D04" else str(doc["value"]) + " " + unit
        lines.append(f"| {key}：{display} | CANON `cases[id={key}]`；`{case['table']}.{case['column']}`，`cfg_k=1` | 规则讲解示例；离线 V1.2 种子为 {db['value']} {unit}，不冒充实时线上查询 |")
    lines += ["", "D04 的 1800 分对应曙环直售礼包的示例价；同对象离线种子为 2300 分（¥23.00），两者不得混用。此处没有连接线上 MySQL，当前线上售价仍须查 `starfield_cfg.sx_cm_offer`。", "",
              "表格中的“已有”仅指 `TABLE_MANIFEST.json` 已声明相应字段，不代表相关界面、支付、邮件补发或协议已经实现。", "",
              "其他余额、奖励数量、未确认价格、折扣率、玩家等级与战力使用 `--` 或留空。未经 CANON 支持的周期、永久限购次数、触发时效和特权解锁等级均待确认，不采用输入稿中的其他例值作为现行配置事实。", "",
              "依据定位：`CANON_TRUTH.yaml#domains.A`、`#cases[D01,D02,D04]`、`#units.fen`；`mysql/TABLE_MANIFEST.json` 的相关表字段；SQL 种子对应表 `cfg_k=1`。本稿未更改既有 `knowledge/a/SF_A01.md`。", ""]
    return "\n".join(lines)


def clarify_design(body: str) -> str:
    brief = "> **实施与数值口径**：每日补给、触发特惠、限时弹促及分页交互均为本次模拟设计提案，未验证已实现；已有字段不等于已有功能。¥18.00 仅是 CANON D04 中曙环直售礼包的 1800 分示例价，同对象离线 V1.2 种子为 2300 分（¥23.00）；未查询实时库。未经依据确认的数值使用 --。完整依据见文末核验表。\n\n"
    body = body.replace("## 一、设计目的", brief + "## 一、设计目的", 1)
    body = body.replace("V1.0 期先按以下 5 大类落地基础框架", "本次模拟设计建议 V1.0 按以下 5 大类规划基础框架（分类配置与实现待确认）")
    body = body.replace("当前表支持情况", "配置清单字段支持（不代表运行时实现）")
    body = body.replace("服务端返回 / 状态", "服务端返回 / 状态（拟定协议示例）")
    substitutions = {
        "常规按 24 小时周期刷新、单档限购 1 次": "周期 -- 秒、单档限购 -- 次（待确认）",
        "达到特权 1 级后常驻（默认 0 级）": "达到配置门槛后常驻（解锁等级待确认）",
        "永久限购 1 次": "永久限购 -- 次（待确认）",
        "示例持续 7 天": "持续 -- 秒（待确认）",
        "示例持续 1 天": "持续 -- 秒（待确认）",
        "达到特权 1 级后分页出现": "达到配置门槛后分页出现（解锁等级待确认）",
        "本周期内每个礼包限购 1 次，具体以按钮角标为准": "本周期限购以服务端配置为准，未确认时显示 --",
        "如 `300%`": "如 `折扣待定`",
        "页面上半部居中放置领航员/星舰半身立绘占位区": "页面上半部放置领航员或星舰主视觉（本稿采用原创星舰效果，正式立绘与资源键待确认）",
        "中部为领航员立绘占位区": "中部为原创星舰机库效果，正式领航员立绘缺失待补",
    }
    for source, target in substitutions.items():
        body = body.replace(source, target)
    figure_notes = {
        "图1": "玩家名甲为示例；等级、战力、余额及入口剩余时间未知，使用占位。入口显隐是模拟设计，未验证客户端实现。",
        "图2": "分页与排序为模拟设计，特权解锁等级待确认；货币余额使用占位。",
        "图3": "每日分类及免费礼盒是模拟设计；刷新倒计时待确认，不套用 D02。只有曙环直售礼包展示 D04 的 ¥18.00 示例价，其他未确认价格使用占位。",
        "图5": "D04 示例对象为曙环直售礼包，1800 分仅示范按钮排版；折扣和奖励数量未知，不表示实配。",
        "图6": "按钮展示借用 D01 / D04 的曙环对象示例；赠送绝对数量与折扣值待确认，未将示例当作当前实配。",
        "图8": "仅曙环示例卡使用 D01 / D02 / D04；其他补给卡的价格、限购及刷新时间均为占位，分组推档尚待实现评审。",
        "图9": "弹促形态为模拟设计；按钮仅借用 D04 示例价演示排版，不证明该形态已上线或其售价已确定。其他数量与剩余时间使用占位。",
    }
    amended = []
    for line in body.splitlines():
        for key, note in figure_notes.items():
            if line.startswith("> **【" + key + " 说明】**"):
                line += " " + note
        amended.append(line)
    lines = [line.replace("线框", "效果图") if line.startswith("![") else line for line in amended]
    return "\n".join(lines) + "\n"
