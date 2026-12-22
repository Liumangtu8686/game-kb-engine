"""从SQL AST读取结构与INSERT，清单不依赖生成器目录。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import sqlglot
from sqlglot import exp
from sqlglot.errors import ErrorLevel


@dataclass
class ParsedPack:
    tables: dict = field(default_factory=dict)
    rows: dict = field(default_factory=dict)
    foreign_keys: int = 0
    native_json: int = 0


def parse_column(column: exp.ColumnDef) -> dict:
    comments = [c.args["kind"].this.this for c in column.args.get("constraints", [])
                if isinstance(c.args.get("kind"), exp.CommentColumnConstraint)]
    return {"name": column.name, "type": column.args["kind"].sql(dialect="mysql"),
            "comment": comments[0] if comments else ""}


def parse_create(node: exp.Create, metadata: dict, path: Path, pack: ParsedPack) -> None:
    schema = node.this
    name = schema.this.name
    if name in pack.tables:
        raise ValueError("存在重复建表语句：" + name)
    columns = [parse_column(c) for c in schema.expressions if isinstance(c, exp.ColumnDef)]
    keys = [p.name for pk in schema.find_all(exp.PrimaryKey) for p in pk.expressions]
    comment = node.find(exp.SchemaCommentProperty)
    pack.foreign_keys += len(list(node.find_all(exp.ForeignKey)))
    pack.native_json += sum(c["type"].upper() == "JSON" for c in columns)
    pack.tables[name] = {"table_name": name, **metadata,
                         "table_comment": comment.this.this if comment else "",
                         "pk_columns": keys, "columns": columns,
                         "seed_row_count": 0, "sql_file": path.name}
    pack.rows[name] = []


def parse_insert(node: exp.Insert, pack: ParsedPack) -> None:
    name = node.this.this.name
    if name not in pack.tables:
        raise ValueError("INSERT引用尚未声明的表：" + name)
    names = [c.name for c in node.this.expressions]
    expected = [c["name"] for c in pack.tables[name]["columns"]]
    if names != expected or not isinstance(node.expression, exp.Values):
        raise ValueError("INSERT字段必须按DDL顺序完整列出且仅支持VALUES")
    for row in node.expression.expressions:
        if len(row.expressions) != len(names):
            raise ValueError("INSERT列数不一致")
        if not all(isinstance(v, exp.Literal) for v in row.expressions):
            raise ValueError("模拟种子仅接受字面量")
        values = [v.this if v.is_string else int(v.this) for v in row.expressions]
        pack.rows[name].append(dict(zip(names, values)))
    pack.tables[name]["seed_row_count"] = len(pack.rows[name])


def parse_pack(init_dir: Path) -> ParsedPack:
    pack = ParsedPack()
    for path in sorted(init_dir.glob("*.sql")):
        if path.name == "99_readonly_user.sql":
            continue
        text = path.read_text(encoding="utf-8")
        metas = [json.loads(m) for m in re.findall(r"^-- @table (.+)$", text, re.M)]
        cursor = 0
        for node in sqlglot.parse(text, read="mysql", error_level=ErrorLevel.RAISE):
            if isinstance(node, exp.Create) and node.args.get("kind") == "TABLE":
                if cursor >= len(metas):
                    raise ValueError("缺失表元数据标签")
                parse_create(node, metas[cursor], path, pack)
                cursor += 1
            elif isinstance(node, exp.Insert):
                parse_insert(node, pack)
            elif isinstance(node, exp.Use):
                if node.this.name != "starfield_cfg":
                    raise ValueError("禁止切换至模拟库以外")
            elif isinstance(node, exp.Create) and node.args.get("kind") == "DATABASE":
                if node.this.name != "starfield_cfg":
                    raise ValueError("禁止创建模拟库以外的数据库")
            elif node is not None:
                raise ValueError("种子包包含非预期SQL语句")
        if cursor != len(metas):
            raise ValueError("标签与建表数不一致")
    return pack
