"""独立的文本规模检查，不引入MySQL包或额外运行环境。"""
from __future__ import annotations

import ast
from pathlib import Path


def validate_files(root: Path) -> dict:
    maximum=0
    functions=0
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix not in {".py",".sql",".yaml",".json",".md",".txt",".example"}:
            continue
        text=path.read_text(encoding="utf-8")
        lines=len(text.splitlines())
        maximum=max(maximum,lines)
        if lines>800:
            raise ValueError("文件超过800行："+path.name)
        if path.suffix==".py":
            for node in ast.walk(ast.parse(text)):
                if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    length=node.end_lineno-node.lineno+1
                    functions=max(functions,length)
                    if length>120:
                        raise ValueError("函数超过120行："+node.name)
    return {"max_file_lines":maximum,"max_function_lines":functions}
