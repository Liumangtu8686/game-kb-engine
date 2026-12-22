"""入口、通用框架与分页线框；所有新增交互均为用户稿中的设计约定。"""
from __future__ import annotations

from supply_wireframe import Wireframe


def entry(c: Wireframe, values: dict) -> None:
    c.heading("主界面 / 星港")
    c.placeholder((460, 560, 1090, 790), "星港场景 / 建筑轮廓占位（不使用原画）")
    c.box((150, 600, 260, 260), edge="yellow")
    c.label("1 常驻入口", 175, 640, 220, 60)
    c.button("补给", (175, 735, 205, 90))
    c.dot(375, 612)
    c.box((1580, 600, 280, 325), edge="cyan", dashed=True)
    c.label("2 动态入口", 1600, 640, 240, 60)
    c.button("限时弹促", (1600, 735, 240, 90))
    c.label("有礼包才出现", 1600, 850, 240, 60, "small")
    c.box((175, 1470, 1640, 310), "background")
    c.label("3 红点：有未领免费礼盒 → 显示；领取成功 → 消失", 215, 1515, 1550, 100)
    c.label("4 全部买完或礼包到期 → 隐藏右侧动态入口", 215, 1640, 1550, 100)


def overall(c: Wireframe, values: dict) -> None:
    c.box((145, 335, 600, 130), edge="blue", dashed=True)
    c.label("1 分页标题 / 预留 6 字", 175, 375, 530, 70)
    c.box((1220, 335, 630, 130), edge="green", dashed=True)
    c.label("2 晶核余额  +  / 星铢按需", 1250, 375, 570, 70, "small")
    c.placeholder((155, 550, 1690, 1030), "共用内容容器：仅此区随分页切换")
    c.box((145, 1660, 1710, 200), edge="magenta", dashed=True)
    c.label("3 横滑分页栏 · 左右滑动查看更多", 180, 1685, 1550, 60, "small")
    c.tabs(1755)
    c.button("4 返回", (165, 1450, 240, 95))


def daily(c: Wireframe, values: dict) -> None:
    c.heading("1 每日补给")
    c.label("本周期限购以按钮角标为准 / 刷新剩余：服务端校时", 160, 450, 1600, 90)
    c.placeholder((170, 580, 1190, 500), "2 领航员 / 星舰立绘占位 · 资源键待确认")
    c.box((1445, 590, 350, 260), "background")
    c.label("免费礼盒", 1500, 655, 270, 70)
    c.label("可领取", 1520, 760, 240, 60, "small")
    c.dot(1780, 605)
    c.box((170, 1160, 1625, 455))
    c.label("3 补给包名称 / 购买立得", 210, 1200, 900, 70)
    c.slots(210, 1325, count=3)
    c.half_slot(720, 1325, width=75)
    c.button(values["price"], (1270, 1390, 450, 100))
    c.label("额外赠送：按配置显隐", 1230, 1270, 480, 100, "small")
    c.label("4 卡片列表纵向滚动 / 道具栏横滑", 210, 1510, 1250, 70, "small")
    c.tabs()


def routine(c: Wireframe, values: dict) -> None:
    c.heading("1 周期补给")
    for i, name in enumerate(("曙环补给货架", "其他货架 / 按配置排序")):
        y = 510 + i * 535
        c.box((170, y, 1625, 475))
        c.label(name, 210, y + 35, 1050, 65, "subtitle")
        c.label("2 刷新：" + values["refresh"], 210, y + 125, 1040, 80, "small")
        c.slots(210, y + 235, count=3)
        c.placeholder((1395, y + 45, 350, 150), "装饰图占位")
        c.label(values["quota"], 1290, y + 225, 420, 65, "small")
        c.button(values["price"], (1280, y + 320, 450, 100))
    c.label("3 买完当前档 → 就地切换下一档；组内最后一档售罄才置灰", 190, 1620, 1640, 70, "small")
    c.tabs(1735, selected=2)
