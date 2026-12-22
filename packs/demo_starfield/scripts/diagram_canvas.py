"""Pillow研发画布：按真实字体宽度换行，记录文字框并拒绝溢出/碰撞。"""
from __future__ import annotations

from pathlib import Path
import math

from PIL import Image, ImageDraw, ImageFont

from font_coverage import font_codepoints


class Canvas:
    def __init__(self, style: dict, font_path: Path):
        self.style = style
        self.image = Image.new("RGB", (style["width"],style["height"]), style["colors"]["background"])
        self.draw = ImageDraw.Draw(self.image)
        self.fonts = {k:ImageFont.truetype(str(font_path),v) for k,v in style["font_sizes"].items()}
        self.codepoints = font_codepoints(font_path)
        self.boxes = []
        self.texts = []

    def text(self, text: str, rect: tuple, size: str = "body", color: str = "text") -> None:
        x,y,w,h = rect
        font = self.fonts[size]
        lines = []
        for paragraph in str(text).split("\n"):
            line = ""
            for char in paragraph:
                if not char.isspace() and ord(char) not in self.codepoints:
                    raise ValueError("字体缺字，拒绝输出方框")
                if line and self.draw.textlength(line+char,font=font)>w:
                    lines.append(line)
                    line = ""
                line += char
            lines.append(line)
        pitch = self.style["font_sizes"][size] + 15
        if len(lines)*pitch > h:
            raise ValueError(f"文字容器溢出：{text[:40]}")
        for line in lines:
            if line:
                box = self.draw.textbbox((x,y),line,font=font,anchor="lt")
                if box[0]<0 or box[1]<0 or box[2]>self.image.width or box[3]>self.image.height:
                    raise ValueError("文字越出画布")
                for prior in self.boxes:
                    if max(box[0],prior[0])<min(box[2],prior[2]) and max(box[1],prior[1])<min(box[3],prior[3]):
                        raise ValueError("文字重叠")
                self.draw.text((x,y),line,font=font,fill=self.style["colors"][color],anchor="lt")
                self.boxes.append(box)
            y += pitch
        self.texts.append(str(text))

    def panel(self, rect: tuple, title: str, body: str) -> None:
        x,y,w,h = rect
        self.draw.rounded_rectangle((x,y,x+w,y+h),radius=20,
                                    fill=self.style["colors"]["white"],outline=self.style["colors"]["border"],width=3)
        self.text(title,(x+28,y+24,w-56,60),"subtitle","navy")
        if body:
            self.text(body,(x+28,y+102,w-56,h-126),"body")

    def arrow(self, start: tuple, end: tuple, color: str = "accent") -> None:
        fill = self.style["colors"][color]
        self.draw.line((start,end),fill=fill,width=5)
        angle = math.atan2(end[1]-start[1],end[0]-start[0])
        points = [end, (end[0]-20*math.cos(angle-0.45),end[1]-20*math.sin(angle-0.45)),
                  (end[0]-20*math.cos(angle+0.45),end[1]-20*math.sin(angle+0.45))]
        self.draw.polygon(points,fill=fill)
