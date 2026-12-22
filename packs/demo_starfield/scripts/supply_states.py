"""领取态、卡片差分、挂件显隐及弹窗细节。"""
from __future__ import annotations

from supply_wireframe import Wireframe


def free_claimed(c: Wireframe, values: dict) -> None:
    for i, title in enumerate(("1 未领 / 可点击", "2 已领 / 禁用点击")):
        x = 170 + i * 845
        c.label(title, x + 20, 450, 735, 80, "subtitle")
        c.box((x + 20, 650, 700, 710), "background")
        c.box((x + 155, 800, 430, 270), "white" if i == 0 else "border")
        c.label("免费礼盒", x + 270, 895, 280, 80)
        if i == 0:
            c.dot(x + 580, 805)
        else:
            c.draw.line([(x + 455, 1040), (x + 495, 1080), (x + 570, 975)], fill="#348267", width=14)
        c.button("直接领奖" if i == 0 else "本周期已领取", (x + 125, 1170, 490, 105), i == 0)
    c.arrow((840, 1000), (1000, 1000))
    c.label("3 服务端确认领取成功 → 去红点、压暗、显示绿勾", 215, 1470, 1580, 110)
    c.label("4 下次刷新 → 重新拉取状态；失败时不得先标已领", 215, 1630, 1580, 110)


def card(c: Wireframe, values: dict, decorations: bool = False) -> None:
    titles = ("1 有配置 / 显示挂件", "2 无配置 / 不留空框") if decorations else ("1 可购态", "2 已售罄态")
    for i, title in enumerate(titles):
        x = 150 + i * 865
        c.label(title, x + 20, 410, 790, 80, "subtitle")
        c.box((x, 560, 810, 1070))
        c.label("曙环直售礼包", x + 30, 620, 730, 70, "subtitle")
        c.label("购买立得：按奖励配置", x + 30, 740, 730, 80, "small")
        c.slots(x + 30, 890, count=3, width=170)
        c.half_slot(x + 600, 890)
        c.label("← 道具横滑 / 点击 Tip →", x + 30, 1060, 730, 70, "small")
        if i == 0:
            c.box((x + 495, 500, 290, 100), "background", "magenta")
            c.label("折扣展示待定", x + 515, 525, 245, 65, "small")
            c.box((x + 40, 1190, 610, 110), "background", "cyan")
            c.label("额外赠送：数量来源待定", x + 60, 1220, 560, 65, "small")
        c.label(values["quota"] + "（示例）", x + 40, 1340, 730, 70, "small")
        enabled = decorations or i == 0
        c.button(values["price"] if enabled else "已售罄", (x + 40, 1450, 720, 100), enabled)
    c.label("3 赠送气泡：售罄隐藏；折扣角标：无配置隐藏", 190, 1710, 1680, 70, "small")
    c.label("4 所示价格与限购用于布局示例；当前值须查配置", 190, 1810, 1680, 70, "small")


def card_states(c: Wireframe, values: dict) -> None:
    card(c, values)


def badge_bubble(c: Wireframe, values: dict) -> None:
    card(c, values, decorations=True)


def reward(c: Wireframe, values: dict) -> None:
    c.heading("购买结果 / 原分页遮罩")
    c.box((280, 510, 1490, 1150))
    c.label("1 获得奖励", 780, 565, 700, 90, "subtitle")
    c.label("2 以服务端已到账清单为准", 480, 710, 1170, 80)
    for row in range(2):
        c.slots(490, 860 + row * 210, count=4, width=220, gap=40)
        c.label("数量角标读取 qty_n；名称经 name_tid 关联文本", 490, 1000 + row * 210, 1120, 70, "small")
    c.button("3 领取", (610, 1410, 830, 115))
    c.label("4 关闭 → 回原分页 → 重读配额与卡片状态", 380, 1730, 1450, 100)


def limited(c: Wireframe, values: dict) -> None:
    c.heading("主界面 / 动态入口已打开")
    c.box((350, 500, 1300, 1250))
    c.label("1 限时弹促礼包", 420, 555, 900, 80, "subtitle")
    c.button("X", (1510, 535, 95, 95))
    c.label("礼包说明 / 消失倒计时：由服务器返回", 420, 680, 1120, 90)
    c.placeholder((490, 840, 1020, 290), "2 主视觉占位 · 资源键待确认")
    c.slots(490, 1210, count=4, width=220, gap=30)
    c.label("3 限购：" + values["quota"] + "（示例）", 610, 1410, 1000, 70, "small")
    c.button(values["price"], (610, 1535, 830, 110))
    c.button("<", (160, 1010, 125, 110))
    c.button(">", (1715, 1010, 125, 110))
    c.label("4 多礼包：按剩余时间升序；单礼包：隐藏两侧箭头", 190, 1810, 1640, 70, "small")
