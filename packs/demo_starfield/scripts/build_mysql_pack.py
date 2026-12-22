"""显式构建独立SQL文件；不会建立任何数据库连接。"""
from __future__ import annotations

import json
import logging
from collections import defaultdict

import yaml

from catalog import all_specs
from pack_model import ROOT, common_fields, primary_columns
from seed_values import seed_rows

LOGGER = logging.getLogger(__name__)


def sql_literal(value: object) -> str:
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return str(value)


def table_sql(spec: object, canon: dict) -> str:
    fields = common_fields(spec)
    meta = {"simulated": True, "domain": spec.domain, "category": spec.category,
            "seed_kind": "detail" if spec.detail or spec.name in {"sx_it_core", "sx_txt_locale"} else "main",
            "logical_relations": [{"column": k, "target_table": v.split(".")[0],
                                   "target_column": v.split(".")[1], "optional_zero": k in {"prior_k", "next_k"}}
                                  for k, v in spec.relations.items()]}
    for n, _, _ in fields:
        if n in {"parts_s", "cost_s", "reward_s"}:
            meta["logical_relations"].append({"column":n, "target_table":"sx_it_core",
                                               "target_column":"cfg_k", "encoding":"reward_v1"})
    definitions = [f"  `{n}` {t} NOT NULL COMMENT {sql_literal(c)}" for n, t, c in fields]
    pk = ", ".join(f"`{p}`" for p in primary_columns(spec))
    definitions.append(f"  PRIMARY KEY ({pk})")
    comment = sql_literal("模拟数据：" + spec.purpose)
    create = f"CREATE TABLE `{spec.name}` (\n" + ",\n".join(definitions)
    create += f"\n) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT={comment};\n"
    names = ", ".join(f"`{n}`" for n, _, _ in fields)
    rows = seed_rows(spec, canon)
    values = ["(" + ", ".join(sql_literal(r[n]) for n, _, _ in fields) + ")" for r in rows]
    insert = f"INSERT INTO `{spec.name}` ({names}) VALUES\n" + ",\n".join(values) + ";\n"
    return "-- @table " + json.dumps(meta, ensure_ascii=False) + "\n" + create + insert


def main() -> None:
    canon = yaml.safe_load((ROOT / "CANON_TRUTH.yaml").read_text(encoding="utf-8"))
    groups = defaultdict(list)
    for spec in all_specs():
        groups[spec.category].append(spec)
    out = ROOT / "mysql" / "init"
    out.mkdir(parents=True, exist_ok=True)
    bootstrap = "-- simulated: true；独立模拟库，禁止对旧实例执行\n"
    bootstrap += "CREATE DATABASE IF NOT EXISTS `starfield_cfg` CHARACTER SET utf8mb4;\n"
    (out / "00_database.sql").write_text(bootstrap, encoding="utf-8")
    for number, (category, tables) in enumerate(groups.items(), 1):
        tag = tables[0].domain.lower()
        filename = f"{number:02d}_domain_{tag}_{tables[0].name[3:5]}.sql"
        text = "-- simulated: true；" + category + "\nUSE `starfield_cfg`;\n\n"
        text += "\n".join(table_sql(t, canon) for t in tables)
        if len(text.splitlines()) > 800:
            raise ValueError("SQL文件超过800行，必须拆分业务域")
        (out / filename).write_text(text, encoding="utf-8", newline="\n")
    LOGGER.info("已生成100张原创模拟表；请单独运行verify_mysql_pack.py")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()
