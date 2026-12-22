"""Wave 1A共享读取层；只读构建真值与SQL解析清单。"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE = ROOT / "knowledge"
SPECS = ROOT / "specs" / "wave1a.yaml"


@dataclass
class Context:
    canon: dict
    tables: dict
    budget: dict
    documents: list

    def column(self, table: str, name: str) -> dict:
        return next(c for c in self.tables[table]["columns"] if c["name"] == name)

    def case(self, key: str) -> dict:
        return next(c for c in self.canon["cases"] if c["id"] == key)


def load_context() -> Context:
    canon = yaml.safe_load((ROOT / "CANON_TRUTH.yaml").read_text(encoding="utf-8"))
    manifest = json.loads((ROOT / "mysql/TABLE_MANIFEST.json").read_text(encoding="utf-8"))
    specs = yaml.safe_load(SPECS.read_text(encoding="utf-8"))
    tables = {t["table_name"]: t for t in manifest["tables"]}
    context = Context(canon, tables, specs["budget"], specs["documents"])
    for doc in context.documents:
        for table in doc["tables"]:
            if table not in tables:
                raise ValueError("文档规格引用不存在的表")
    return context


def image_specs(context: Context) -> list[dict]:
    result = []
    for doc in context.documents:
        for number, kind in enumerate(doc["diagrams"], 1):
            result.append({"id":f"{doc['id']}_{kind}", "file":f"{doc['id']}_{kind}.png",
                           "doc_id":doc["id"], "number":number, "type":kind,
                           "title":doc["title"], "domain":doc["domain"],
                           "tables":doc["tables"], "focus":doc["focus"]})
    return result
