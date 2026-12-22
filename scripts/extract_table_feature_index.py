"""Extract a reviewable table-to-feature routing index from source and MySQL metadata."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import yaml

from engine.db_mcp.config import DBMCPSettings

TABLE_REF_RE = re.compile(
    r"\b(?:FROM|JOIN|UPDATE|INTO|TABLE)\s+[`\"]?([A-Za-z0-9_]+)[`\"]?",
    re.IGNORECASE,
)
SOURCE_EXTENSIONS = {".sql", ".xml", ".java", ".kt", ".py", ".go", ".cs", ".json", ".yaml", ".yml", ".md"}
FEATURE_RULES = (
    (r"announcement|notice|公告", "运营配置", ["公告", "公告发布"]),
    (r"email|mail|邮件", "通知配置", ["邮件通知", "SMTP"]),
    (r"pay|order|product|shop|pack|payment|支付|礼包|商品", "商业化", ["商品", "支付订单", "礼包购买"]),
    (r"user|account|player|用户|玩家", "用户体系", ["用户账户", "额度/会员"]),
    (r"log|日志", "审计与用量", ["行为日志", "用量统计"]),
    (r"server|config|配置", "系统配置", ["系统参数"]),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", action="append", default=[], help="扫描 SQL/DAO/Mapper/文档根目录")
    parser.add_argument("--output", default="var/default/table_feature_index.yaml")
    parser.add_argument("--no-live-db", action="store_true", help="不连接只读配置库，仅使用源码引用生成索引")
    parser.add_argument("--config-only", action="store_true", help="只输出源码引用到的配置表")
    parser.add_argument("--database", action="append", default=[], help="覆盖待提取的数据库名，可重复传入")
    parser.add_argument("--check-only", action="store_true", help="只检测索引是否需要更新，不写文件")
    return parser.parse_args()


def scan_sources(root_paths: list[Path]) -> tuple[dict[str, set[str]], dict[str, list[str]]]:
    references: dict[str, set[str]] = defaultdict(set)
    evidence: dict[str, list[str]] = defaultdict(list)
    for root in root_paths:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in SOURCE_EXTENSIONS:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            matches = {match.lower() for match in TABLE_REF_RE.findall(text)}
            for table in matches:
                references[table].add(str(path))
                if len(evidence[table]) < 8:
                    evidence[table].append(str(path))
    return references, evidence


def feature_guess(table_name: str, comment: str = "") -> tuple[str, list[str], str]:
    haystack = f"{table_name} {comment}".lower()
    for pattern, domain, features in FEATURE_RULES:
        if re.search(pattern, haystack, re.IGNORECASE):
            return domain, list(features), f"管理{comment or table_name}相关的业务配置或运行记录。"
    return "待确认", [table_name], "管理该业务表对应的配置或运行记录。"


def cfg_entry_to_metadata(table_name: str, db_name: str) -> dict[str, Any]:
    return {
        "db_name": db_name,
        "table_name": table_name,
        "table_comment": f"配置表 {table_name}",
        "columns": [],
    }


def read_mysql_metadata(settings: DBMCPSettings, databases: list[str]) -> list[dict[str, Any]]:
    import pymysql

    settings.validate_database_scope()
    targets = databases or list(settings.allowed_databases)
    invalid = [name for name in targets if name.lower() not in settings.allowed_databases]
    if invalid:
        raise ValueError(f"database is outside ALLOWED_DATABASES: {', '.join(invalid)}")
    connection = pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        charset=settings.mysql_charset,
        connect_timeout=settings.mysql_connect_timeout,
        read_timeout=settings.mysql_read_timeout,
        cursorclass=pymysql.cursors.DictCursor,
    )
    try:
        rows: list[dict[str, Any]] = []
        with connection.cursor() as cursor:
            for database in targets:
                cursor.execute(
                    "SELECT TABLE_NAME, TABLE_COMMENT FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA=%s AND TABLE_TYPE IN ('BASE TABLE', 'VIEW') "
                    "ORDER BY TABLE_NAME",
                    (database,),
                )
                for table in cursor.fetchall():
                    cursor.execute(
                        "SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_KEY, "
                        "COLUMN_DEFAULT, COLUMN_COMMENT FROM information_schema.COLUMNS "
                        "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION",
                        (database, table["TABLE_NAME"]),
                    )
                    rows.append(
                        {
                            "db_name": database,
                            "table_name": table["TABLE_NAME"],
                            "table_comment": table["TABLE_COMMENT"] or "",
                            "columns": cursor.fetchall(),
                        }
                    )
        return rows
    finally:
        connection.close()


def make_entry(metadata: dict[str, Any], refs: dict[str, set[str]], evidence: dict[str, list[str]]) -> dict[str, Any]:
    table_name = str(metadata["table_name"])
    comment = str(metadata.get("table_comment") or "")
    domain, features, summary = feature_guess(table_name, comment)
    columns = metadata.get("columns") or []
    key_columns = [
        {
            "name": col["COLUMN_NAME"],
            "role": "primary_key" if col.get("COLUMN_KEY") == "PRI" else "business_field",
            "type": col.get("COLUMN_TYPE", ""),
            "nullable": col.get("IS_NULLABLE") == "YES",
            "description": col.get("COLUMN_COMMENT") or "# TODO: 补充业务字段含义",
        }
        for col in columns
        if col.get("COLUMN_KEY") == "PRI" or col.get("COLUMN_NAME") in {
            "product_id", "user_id", "state", "type", "data_version", "deleted", "price", "use_type"
        }
    ]
    table_refs = sorted(refs.get(table_name.lower(), set()))
    return {
        "db_name": metadata["db_name"],
        "table_name": table_name,
        "domain": [domain],
        "features": features,
        "business_summary": summary,
        "key_columns": key_columns or [{"name": "# TODO: inspect columns", "role": "business_field"}],
        "related_tables": [],
        "gotchas": [
            "软删除字段 deleted 的取值与生效条件需要按业务确认",
            "data_version 可能参与配置发布或缓存失效，查询时需确认版本语义",
            "# TODO: 补充策划口语别名、单位和生效条件",
        ],
        "evidence": {"source_files": table_refs[:8], "metadata": bool(columns)},
    }


def add_related_tables(entries: list[dict[str, Any]]) -> None:
    names = {entry["table_name"].lower(): entry["table_name"] for entry in entries}
    for entry in entries:
        related: set[str] = set()
        for column in entry["key_columns"]:
            column_name = str(column.get("name") or "").lower()
            if not column_name.endswith("_id"):
                continue
            stem = column_name[:-3]
            target = names.get(stem) or names.get(f"{stem}s")
            if target and target != entry["table_name"]:
                related.add(target)
        entry["related_tables"] = sorted(related)


def fingerprint(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def main() -> None:
    args = parse_args()
    project_root = PROJECT_ROOT
    source_names = args.source_root or ["sql", "docs", "packs"]
    source_paths = [project_root / name for name in source_names]
    references, evidence = scan_sources(source_paths)
    metadata: list[dict[str, Any]] = []
    settings = DBMCPSettings()
    if not args.no_live_db:
        metadata = read_mysql_metadata(settings, args.database)
        if args.config_only:
            referenced_names = set(references)
            metadata = [item for item in metadata if str(item["table_name"]).lower() in referenced_names]
    if not metadata:
        default_db = (args.database[0] if args.database else settings.mysql_database) or "default_cfg"
        for table_name in sorted(references):
            metadata.append(cfg_entry_to_metadata(table_name, default_db))
    entries = [make_entry(item, references, evidence) for item in sorted(metadata, key=lambda x: (x["db_name"], x["table_name"]))]
    add_related_tables(entries)
    missing_roots = [name for name, path in zip(source_names, source_paths) if not path.exists()]
    schema_fingerprint = fingerprint(
        [{"db_name": item["db_name"], "table_name": item["table_name"], "columns": item.get("columns", [])} for item in metadata]
    )
    source_fingerprint = fingerprint({name: sorted(paths) for name, paths in evidence.items()})
    payload = {
        "version": 1,
        "source": {
            "generated_by": "scripts/extract_table_feature_index.py",
            "source_roots": source_names,
            "missing_roots": missing_roots,
            "database_allowlist": list(settings.allowed_databases),
            "schema_fingerprint": schema_fingerprint,
            "source_fingerprint": source_fingerprint,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "refresh_policy": {
                "schema_change": "发布流水线或迁移完成后重新运行本脚本",
                "row_change": "不重建索引，由 db_mcp 实时查询配置数据",
                "manual_review": "业务映射、别名、单位和生效条件变更后复核 YAML",
            },
            "notes": "索引只保存路由与结构元数据，不保存线上配置行快照。",
        },
        "tables": entries,
    }
    output = project_root / args.output
    if args.check_only:
        old_payload = yaml.safe_load(output.read_text(encoding="utf-8")) if output.exists() else {}
        old_source = old_payload.get("source") or {}
        changed = (
            old_source.get("schema_fingerprint") != schema_fingerprint
            or old_source.get("source_fingerprint") != source_fingerprint
        )
        sys.stdout.write(("changed\n" if changed else "up-to-date\n"))
        raise SystemExit(2 if changed else 0)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as stream:
        stream.write("# 表 -> 业务功能路由索引初稿\n")
        stream.write("# TODO: 补充策划口语别名，并复核每张表的联查关系与生效条件。\n")
        yaml.safe_dump(payload, stream, allow_unicode=True, sort_keys=False)
    sys.stdout.write(f"wrote {output} ({len(entries)} tables)\n")


if __name__ == "__main__":
    main()
