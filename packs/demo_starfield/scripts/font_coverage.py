"""只读TTC/TTF的Unicode cmap；防止Pillow用缺字方框代替中文。"""
from __future__ import annotations

from pathlib import Path
import struct


def font_codepoints(path: Path) -> set[int]:
    data = path.read_bytes()
    base = struct.unpack_from(">I", data, 12)[0] if data[:4] == b"ttcf" else 0
    table_count = struct.unpack_from(">H", data, base + 4)[0]
    offset = None
    for i in range(table_count):
        tag, _, start, _ = struct.unpack_from(">4sIII", data, base + 12 + i * 16)
        if tag == b"cmap":
            offset = start
    if offset is None:
        raise ValueError("字体没有Unicode cmap")
    count = struct.unpack_from(">H", data, offset + 2)[0]
    points = set()
    for i in range(count):
        platform, encoding, sub = struct.unpack_from(">HHI", data, offset + 4 + i * 8)
        if platform not in {0,3} or (platform == 3 and encoding not in {1,10}):
            continue
        sub += offset
        form = struct.unpack_from(">H", data, sub)[0]
        if form == 4:
            points.update(format4(data, sub))
        elif form == 12:
            groups = struct.unpack_from(">I", data, sub + 12)[0]
            for j in range(groups):
                start, end, glyph = struct.unpack_from(">III", data, sub + 16 + j * 12)
                points.update(range(start if glyph else start+1, end+1))
    return points


def format4(data: bytes, base: int) -> set[int]:
    count = struct.unpack_from(">H", data, base + 6)[0] // 2
    result = set()
    for i in range(count):
        end = struct.unpack_from(">H", data, base + 14 + i * 2)[0]
        start = struct.unpack_from(">H", data, base + 16 + count * 2 + i * 2)[0]
        delta = struct.unpack_from(">h", data, base + 16 + count * 4 + i * 2)[0]
        ro_at = base + 16 + count * 6 + i * 2
        ro = struct.unpack_from(">H", data, ro_at)[0]
        for code in range(start, min(end,65534)+1):
            glyph = (code + delta) & 65535
            if ro:
                glyph = struct.unpack_from(">H", data, ro_at + ro + 2 * (code-start))[0]
                glyph = ((glyph + delta) & 65535) if glyph else 0
            if glyph:
                result.add(code)
    return result
