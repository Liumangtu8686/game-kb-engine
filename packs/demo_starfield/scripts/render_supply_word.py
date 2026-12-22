"""本机 WPS COM 只读预览；不写回 DOCX，源指纹须保持不变。"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import win32com.client


def render(source: Path, destination: Path) -> None:
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    app = win32com.client.DispatchEx("KWPS.Application")
    app.Visible = False
    app.DisplayAlerts = 0
    document = None
    try:
        document = app.Documents.Open(str(source.resolve()), False, True)
        document.ExportAsFixedFormat(str(destination.resolve()), 17)
    finally:
        if document is not None:
            document.Close(False)
        app.Quit()
    if hashlib.sha256(source.read_bytes()).hexdigest() != before:
        raise ValueError("预览时 DOCX 发生变化")
    if not destination.is_file() or not destination.stat().st_size:
        raise ValueError("未能导出有效 PDF")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    render(args.source, args.destination)
