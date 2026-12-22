"""结构、关系、真值及模拟数据质量验证；不建立外部连接。"""
from __future__ import annotations

from collections import Counter
from decimal import Decimal
import ast
import re

from pack_model import QUOTAS
from sql_pack_parser import ParsedPack


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def selected_value(pack: ParsedPack, table: str, selector: dict, column: str) -> object:
    rows = [r for r in pack.rows[table] if all(r[k] == v for k, v in selector.items())]
    require(len(rows) == 1, "真值目标必须精确命中一行")
    return rows[0][column]


def normalize(value: object, unit: str, canon: dict) -> tuple:
    spec = canon["units"][unit]
    return spec["canonical"], Decimal(str(value)) * Decimal(spec["factor"])


def validate_truth(pack: ParsedPack, canon: dict) -> list[dict]:
    require(canon["simulated"] is True, "真值必须显式标记模拟数据")
    cases = canon["cases"]
    counts = Counter(c["kind"] for c in cases)
    require(counts == {"example_difference":4, "historical_difference":4,
                       "equivalent_units":2, "different_objects":2}, "必须包含8差异与4防误报用例")
    require(len({c["id"] for c in cases}) == 12, "用例ID必须唯一")
    examples = {c["dimension"] for c in cases if c["kind"] == "example_difference"}
    require(examples == {"限购", "刷新间隔", "冷却", "价格"}, "示例差异维度不完整")
    histories = {c["dimension"] for c in cases if c["kind"] == "historical_difference"}
    require(histories == {"数量上限", "功能开关", "概率", "消耗调整"}, "历史差异维度不完整")
    outcomes = []
    for case in cases:
        db = case["database"]
        actual = selected_value(pack, case["table"], case["selector"], case["column"])
        require(actual == db["value"], "种子与真值不一致：" + case["id"])
        require(db["version"] == canon["current_version"], "DB必须仅为当前版本")
        difference = normalize(case["document"]["value"], case["document"]["unit"], canon) != normalize(actual, db["unit"], canon)
        require(difference == case["expected_difference"], "用例差异分类不符")
        if "distractor" in case:
            d = case["distractor"]
            v = selected_value(pack, d["table"], d["selector"], d["column"])
            require(v == d["value"] and v != actual, "干扰对象必须真实存在且数值不同")
            require(d["selector"] != case["selector"], "防误报用例必须区分对象")
        outcomes.append({"id": case["id"], "dimension":case["dimension"],
                         "db_value":actual, "expected_difference":difference, "passed":True})
    for entry in canon["evolution"]:
        value = selected_value(pack, entry["table"], entry["selector"], entry["column"])
        require(value == entry["values"][canon["current_version"]], "版本演进当前值不一致")
    return outcomes


def validate_table(table: dict, rows: list, canon: dict) -> None:
    name = table["table_name"]
    fields = {c["name"] for c in table["columns"]}
    require(table["simulated"] is True and "模拟数据" in table["table_comment"], "表缺少模拟标记")
    require(table["domain"] in canon["domains"], "表域必须为A–K")
    require(all(c["comment"] for c in table["columns"]), "所有列必须有注释")
    require(table["pk_columns"] and set(table["pk_columns"]) <= fields, "主键缺失或字段不存在")
    lower, upper = (30,100) if table["seed_kind"] == "detail" else (8,30)
    require(lower <= len(rows) <= upper, "种子行数不合配额：" + name)
    keys = [tuple(r[k] for k in table["pk_columns"]) for r in rows]
    require(len(keys) == len(set(keys)), "主键重复：" + name)
    payload_fields = fields - set(table["pk_columns"]) - {"name_tid", "rev_tag", "simulated"}
    require(len(payload_fields) >= 3, "疑似空壳表：" + name)
    payload = [tuple(r[k] for k in sorted(payload_fields)) for r in rows]
    require(len(set(payload)) >= max(3, len(rows) // 3), "无意义重复行比例过高：" + name)
    require(not re.search(r'placeholder|todo|待补|占位', table["table_comment"], re.I), "占位职责")
    for row in rows:
        require(row["simulated"] == 1 and row["rev_tag"] == "V1.2", "种子标识/版本错误")
        for column in table["columns"]:
            validate_scalar(column, row[column["name"]], canon)
        if {"begin_ts", "close_ts"} <= fields:
            require(row["begin_ts"] < row["close_ts"], "绝对窗口顺序错误")
        if {"rank_lo", "rank_hi"} <= fields:
            require(row["rank_lo"] <= row["rank_hi"], "排名分段顺序错误")


def validate_scalar(column: dict, value: object, canon: dict) -> None:
    name = column["name"]
    if name.endswith("_e"):
        choices = canon["enums"].get(name)
        require(choices is not None and value in choices, "枚举未定义或越界：" + name)
    if name.endswith("_b"):
        require(value in {0,1}, "布尔字段值错误")
    if name.endswith("_bp"):
        require(0 <= value <= 10000, "万分比字段越界")
    size = re.fullmatch(r"VARCHAR\((\d+)\)", column["type"], re.I)
    if size:
        require(isinstance(value, str) and len(value) <= int(size[1]), "字符串超长")


def validate_relations(pack: ParsedPack) -> int:
    checked = 0
    for name, table in pack.tables.items():
        for relation in table["logical_relations"]:
            source = relation["column"]
            target = relation["target_table"]
            column = relation["target_column"]
            require(target in pack.tables, "逻辑关联目标表缺失")
            require(source in pack.rows[name][0] and column in pack.rows[target][0], "关联字段缺失")
            values = {r[column] for r in pack.rows[target]}
            for row in pack.rows[name]:
                if relation.get("encoding") == "reward_v1":
                    parts = re.findall(r"item:(\d+)\*(\d+)", row[source])
                    require(bool(parts) and all(int(k) in values and int(n)>0 for k,n in parts), "奖励串引用错误")
                    continue
                require(row[source] in values or (relation.get("optional_zero") and row[source] == 0),
                        "逻辑关联悬空：" + name + "." + source)
            checked += 1
    return checked


def validate_structure(pack: ParsedPack, canon: dict) -> dict:
    require(len(pack.tables) == 100, "总表数必须为100")
    require(Counter(t["category"] for t in pack.tables.values()) == QUOTAS, "19类职责配额不符")
    require({t["domain"] for t in pack.tables.values()} == set(canon["domains"]), "必须覆盖全部11域")
    require(len({t["table_comment"] for t in pack.tables.values()}) == 100, "职责说明不能复制空壳")
    require(pack.foreign_keys == 0 and pack.native_json == 0, "禁止显式FK或原生JSON")
    widths = Counter(len(t["columns"]) for t in pack.tables.values())
    require(max(widths) == 43 and widths[43] == 1, "必须恰有一张43列表")
    require(sum(v for k,v in widths.items() if 21 <= k <= 40) >= 3, "至少3张21–40列宽表")
    require(any(len(t["pk_columns"]) > 1 for t in pack.tables.values()), "缺少复合主键")
    for name, table in pack.tables.items():
        validate_table(table, pack.rows[name], canon)
    return {"table_count":len(pack.tables), "column_count":sum(k*v for k,v in widths.items()),
            "width_distribution":dict(sorted(widths.items())), "max_columns":max(widths),
            "wide_21_40":sum(v for k,v in widths.items() if 21 <= k <= 40),
            "composite_pk_tables":sum(len(t["pk_columns"])>1 for t in pack.tables.values()),
            "seed_rows":sum(len(r) for r in pack.rows.values()),
            "column_types":dict(Counter(c["type"] for t in pack.tables.values() for c in t["columns"])),
            "category_counts":dict(Counter(t["category"] for t in pack.tables.values())),
            "explicit_foreign_keys":pack.foreign_keys, "native_json_columns":pack.native_json}


def validate_files(root: object) -> dict:
    maximum = 0
    functions = 0
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix not in {".py", ".sql", ".yaml", ".json", ".md", ".txt", ".example"}:
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        maximum = max(maximum, len(lines))
        require(len(lines) <= 800, "单文件超800行：" + path.name)
        if path.suffix == ".py":
            tree = ast.parse("\n".join(lines))
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    count = node.end_lineno - node.lineno + 1
                    functions = max(functions, count)
                    require(count <= 120, "函数超120行：" + node.name)
    return {"max_file_lines":maximum, "max_function_lines":functions}
