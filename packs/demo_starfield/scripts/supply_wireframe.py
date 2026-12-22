"""SF_A01 专用 UI 线框组件；复用中文字体与文字碰撞检查。"""
from __future__ import annotations

import os
from pathlib import Path
import re

from diagram_canvas import Canvas

STYLE = {
    "width": 3000, "height": 2100,
    "font_sizes": {"title": 56, "subtitle": 36, "body": 32, "small": 28},
    "colors": {"background": "#F1F4F8", "navy": "#102D50", "text": "#19364E",
               "muted": "#536B80", "white": "#FFFFFF", "border": "#C4D1DD",
               "accent": "#168A9B", "warning": "#AC552A"},
}
def _default_font_candidates() -> tuple[Path, ...]:
    candidates: list[Path] = []
    if env_font := os.environ.get("STARFIELD_FONT_PATH", "").strip():
        candidates.append(Path(env_font))
    windir = os.environ.get("WINDIR")
    if windir:
        fonts_dir = Path(windir) / "Fonts"
        candidates.extend([fonts_dir / "msyh.ttc", fonts_dir / "simhei.ttf"])
    candidates.extend([
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
    ])
    return tuple(candidates)


FONT_CANDIDATES = _default_font_candidates()
PALETTE = {"yellow": "#D19A15", "cyan": "#168A9B", "blue": "#3976C4",
           "green": "#348267", "magenta": "#AC508C", "red": "#D64E59"}


class Wireframe(Canvas):
    def __init__(self, title: str, notes: list[str], font: Path) -> None:
        super().__init__(STYLE, font)
        self.text(title, (85, 55, 2800, 90), "title", "navy")
        self.text("SF_A01 · V1.0 基线 · UI 线框 / 客户端与策划对接", (90, 160, 2700, 65), "subtitle", "muted")
        self.box((85, 280, 1840, 1620))
        self.panel((1990, 280, 925, 1620), "交互与配置标注", "")
        for i, note in enumerate(notes):
            self.text(self.wrap_tokens(note, 865), (2020, 410 + i * 270, 865, 245), "body")
        self.text("图例：实线 = 界面区块；虚线 = 预留 / 标注；灰色 = 禁用；红点 = 未领取。",
                  (90, 1940, 2820, 60), "small", "muted")
        self.text("星域远征 · 模拟研发图 · simulated  |  示例参数以 MySQL starfield_cfg 实配为准",
                  (90, 2020, 2820, 60), "small", "navy")

    def box(self, rect: tuple, fill: str = "white", edge: str = "border", dashed: bool = False) -> None:
        x, y, w, h = rect
        border = PALETTE.get(edge, self.style["colors"].get(edge, edge))
        color = self.style["colors"].get(fill, fill)
        self.draw.rounded_rectangle((x, y, x + w, y + h), radius=16, fill=color,
                                    outline=None if dashed else border, width=4)
        if dashed:
            for xx in range(int(x), int(x + w), 34):
                self.draw.line((xx, y, min(xx + 19, x + w), y), fill=border, width=4)
                self.draw.line((xx, y + h, min(xx + 19, x + w), y + h), fill=border, width=4)
            for yy in range(int(y), int(y + h), 34):
                self.draw.line((x, yy, x, min(yy + 19, y + h)), fill=border, width=4)
                self.draw.line((x + w, yy, x + w, min(yy + 19, y + h)), fill=border, width=4)

    def label(self, value: str, x: int, y: int, width: int = 1500, height: int = 70,
              size: str = "body", color: str = "text") -> None:
        self.text(value, (x, y, width, height), size, color)

    def button(self, title: str, rect: tuple, enabled: bool = True) -> None:
        x, y, w, h = rect
        self.box(rect, "navy" if enabled else "background")
        self.label(title, x + 22, y + 23, w - 44, h - 30, "body", "white" if enabled else "muted")

    def dot(self, x: int, y: int) -> None:
        self.draw.ellipse((x - 13, y - 13, x + 13, y + 13), fill=PALETTE["red"])

    def wrap_tokens(self, text: str, width: int) -> str:
        lines, line = [], ""
        for token in re.findall(r"[A-Za-z_][A-Za-z0-9_.]*|[^A-Za-z_]", text):
            if line and self.draw.textlength(line + token, font=self.fonts["body"]) > width:
                lines.append(line.rstrip())
                line = ""
            line += token
        return "\n".join(lines + [line.rstrip()])

    def placeholder(self, rect: tuple, title: str) -> None:
        x, y, w, h = rect
        self.box(rect, "background", "cyan", True)
        self.label(title, x + 24, y + h // 2 - 20, w - 48, 70, "small", "muted")

    def slots(self, x: int, y: int, count: int = 4, width: int = 150, gap: int = 20) -> None:
        for i in range(count):
            self.box((x + i * (width + gap), y, width, 125), "background")
            self.label("道具" + chr(65 + i), x + i * (width + gap) + 14, y + 35, width - 20, 60, "small")

    def half_slot(self, x: int, y: int, width: int = 85) -> None:
        self.box((x, y, width, 125), "background")
        self.label("…", x + 15, y + 35, width - 20, 60, "small")
        self.draw.line((x + width, y, x + width, y + 125), fill=PALETTE["cyan"], width=4)

    def tabs(self, y: int = 1720, selected: int = 1) -> None:
        for i, name in enumerate(("触发特惠", "每日补给", "周期补给", "航商特权")):
            x = 185 + i * 415
            self.box((x, y, 375, 105), "navy" if i == selected else "white")
            self.label(name, x + 22, y + 23, 330, 70, "body", "white" if i == selected else "navy")

    def heading(self, title: str, y: int = 335) -> None:
        self.label(title, 155, y, 1050, 80, "subtitle", "navy")
        self.label("晶核：读取余额  +", 1300, y + 3, 550, 70, "small")
