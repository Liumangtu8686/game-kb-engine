"""移除效果 PNG 的文本、EXIF 与生成历史元数据；不改变 IDAT 像素流。"""
from __future__ import annotations

import hashlib
from pathlib import Path
import struct
import zlib

from PIL import Image

SAFE_CHUNKS = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"sRGB", b"gAMA", b"cHRM", b"pHYs"}
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def clean_metadata(path: Path) -> dict:
    raw = path.read_bytes()
    if not raw.startswith(PNG_MAGIC):
        raise ValueError("不是PNG")
    with Image.open(path) as image:
        pixels = image.tobytes()
        size = image.size
    position, pieces, removed = len(PNG_MAGIC), [PNG_MAGIC], []
    while position < len(raw):
        length = struct.unpack_from(">I", raw, position)[0]
        end = position + length + 12
        kind = raw[position + 4:position + 8]
        content = raw[position + 8:end - 4]
        expected = struct.unpack_from(">I", raw, end - 4)[0]
        if zlib.crc32(kind + content) & 0xFFFFFFFF != expected:
            raise ValueError("PNG块CRC错误")
        if kind in SAFE_CHUNKS:
            pieces.append(raw[position:end])
        else:
            removed.append(kind.decode("ascii"))
        position = end
    path.write_bytes(b"".join(pieces))
    with Image.open(path) as image:
        if image.size != size or image.tobytes() != pixels:
            raise ValueError("元数据清理改变了图片像素")
    return {"metadata_removed_chunks": removed, "pixels_unchanged": True,
            "original_generated_sha256": hashlib.sha256(raw).hexdigest(),
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
