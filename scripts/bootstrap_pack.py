"""只读幂等 Project Pack 初始化与 Schema 差异巡检工具（绝不导入演示 SQL 种子，绝不覆盖人工映射）。"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import json
import logging
from pathlib import Path
import re
import sys
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.pack_loader import load_required_project_context

logger = logging.getLogger(__name__)
_PROJECT_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
_PREFIX_RE = re.compile(r"^([a-z][a-z0-9]{1,8}_)")


@dataclass(frozen=True)
class SchemaDiff:
    """新旧 TABLE_MANIFEST.json 结构差异摘要。"""

    added_tables: tuple[str, ...] = ()
    removed_tables: tuple[str, ...] = ()
    modified_tables: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    old_fingerprint: str = ""
    new_fingerprint: str = ""

    @property
    def has_changes(self) -> bool:
        return bool(self.added_tables or self.removed_tables or self.modified_tables)

    def to_dict(self) -> dict[str, Any]:
        return {
            "has_changes": self.has_changes,
            "added_tables": list(self.added_tables),
            "removed_tables": list(self.removed_tables),
            "modified_tables": self.modified_tables,
            "old_fingerprint": self.old_fingerprint,
            "new_fingerprint": self.new_fingerprint,
        }


@dataclass(frozen=True)
class BootstrapResult:
    """bootstrap_pack 执行结果摘要。"""

    pack_dir: Path
    created_files: tuple[str, ...]
    preserved_files: tuple[str, ...]
    schema_diff: SchemaDiff
    table_count: int


def _fingerprint_tables(tables: list[dict[str, Any]]) -> str:
    canonical = [
        {
            "name": str(t.get("table_name") or t.get("name") or ""),
            "columns": [
                {
                    "name": str(c.get("name") or ""),
                    "data_type": str(c.get("data_type") or c.get("type") or ""),
                }
                for c in (t.get("columns") or [])
            ],
        }
        for t in sorted(tables, key=lambda item: str(item.get("table_name") or item.get("name") or ""))
    ]
    encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def _normalize_table_entry(raw: dict[str, Any]) -> dict[str, Any]:
    name = str(raw.get("table_name") or raw.get("name") or "").strip()
    comment = str(raw.get("table_comment") or raw.get("comment") or "").strip()
    pk_cols = [str(c) for c in (raw.get("pk_columns") or []) if str(c).strip()]
    columns: list[dict[str, Any]] = []
    for col in raw.get("columns") or []:
        if not isinstance(col, dict):
            continue
        col_name = str(col.get("name") or col.get("COLUMN_NAME") or "").strip()
        if not col_name:
            continue
        columns.append(
            {
                "name": col_name,
                "data_type": str(col.get("data_type") or col.get("COLUMN_TYPE") or col.get("type") or ""),
                "comment": str(col.get("comment") or col.get("COLUMN_COMMENT") or ""),
                "unit": str(col.get("unit") or ""),
            }
        )
        if col.get("COLUMN_KEY") == "PRI" and col_name not in pk_cols:
            pk_cols.append(col_name)
    return {
        "table_name": name,
        "table_comment": comment,
        "domain": str(raw.get("domain") or ""),
        "pk_columns": pk_cols,
        "columns": columns,
    }


def compute_schema_diff(
    old_manifest: dict[str, Any] | None,
    new_manifest: dict[str, Any] | None,
) -> SchemaDiff:
    """计算新旧 TABLE_MANIFEST.json 的新增表、删除表与列变更差异。"""
    old_tables = {
        t["table_name"]: t
        for t in (_normalize_table_entry(r) for r in ((old_manifest or {}).get("tables") or []))
        if t["table_name"]
    }
    new_tables = {
        t["table_name"]: t
        for t in (_normalize_table_entry(r) for r in ((new_manifest or {}).get("tables") or []))
        if t["table_name"]
    }
    added = tuple(sorted(set(new_tables) - set(old_tables)))
    removed = tuple(sorted(set(old_tables) - set(new_tables)))
    modified: dict[str, dict[str, list[str]]] = {}

    for name in sorted(set(old_tables) & set(new_tables)):
        old_cols = {c["name"]: c["data_type"] for c in old_tables[name]["columns"]}
        new_cols = {c["name"]: c["data_type"] for c in new_tables[name]["columns"]}
        added_cols = sorted(set(new_cols) - set(old_cols))
        removed_cols = sorted(set(old_cols) - set(new_cols))
        changed_cols = sorted(
            c for c in (set(old_cols) & set(new_cols)) if old_cols[c] != new_cols[c]
        )
        if added_cols or removed_cols or changed_cols:
            modified[name] = {
                "added_columns": added_cols,
                "removed_columns": removed_cols,
                "type_changed_columns": changed_cols,
            }

    return SchemaDiff(
        added_tables=added,
        removed_tables=removed,
        modified_tables=modified,
        old_fingerprint=_fingerprint_tables(list(old_tables.values())) if old_tables else "",
        new_fingerprint=_fingerprint_tables(list(new_tables.values())) if new_tables else "",
    )


def merge_table_manifest(
    existing_manifest: dict[str, Any] | None,
    scanned_manifest: dict[str, Any],
) -> dict[str, Any]:
    """合并最新只读元数据与人工维护映射（保留已有 domain、comment、unit 与自定义扩展字段）。"""
    old_by_name = {
        str(t.get("table_name") or t.get("name") or ""): t
        for t in ((existing_manifest or {}).get("tables") or [])
        if isinstance(t, dict)
    }
    merged_tables: list[dict[str, Any]] = []
    for raw in scanned_manifest.get("tables") or []:
        norm = _normalize_table_entry(raw)
        old_tbl = old_by_name.get(norm["table_name"]) or {}
        old_cols = {
            str(c.get("name") or ""): c
            for c in (old_tbl.get("columns") or [])
            if isinstance(c, dict)
        }
        merged_cols: list[dict[str, Any]] = []
        for col in norm["columns"]:
            prev_col = old_cols.get(col["name"]) or {}
            merged_col = dict(col)
            if str(prev_col.get("unit") or "").strip():
                merged_col["unit"] = str(prev_col["unit"]).strip()
            if str(prev_col.get("comment") or "").strip() and not merged_col["comment"]:
                merged_col["comment"] = str(prev_col["comment"]).strip()
            merged_cols.append(merged_col)
        merged_tables.append(
            {
                "table_name": norm["table_name"],
                "table_comment": norm["table_comment"] or str(old_tbl.get("table_comment") or old_tbl.get("comment") or ""),
                "domain": str(old_tbl.get("domain") or norm["domain"] or ""),
                "pk_columns": norm["pk_columns"] or list(old_tbl.get("pk_columns") or []),
                "columns": merged_cols,
            }
        )

    return {
        "database": str(scanned_manifest.get("database") or (existing_manifest or {}).get("database") or ""),
        "table_count": len(merged_tables),
        "tables": merged_tables,
    }


def scan_mysql_readonly_metadata(database: str) -> dict[str, Any]:
    """只读查询 MySQL information_schema 生成 TABLE_MANIFEST 结构（严禁执行任何写操作）。"""
    import pymysql

    from engine.db_mcp.config import DBMCPSettings

    settings = DBMCPSettings()
    settings.validate_database_scope()
    target_db = database.strip() or settings.mysql_database
    if target_db.lower() not in settings.allowed_databases:
        raise ValueError(f"目标数据库 {target_db} 不在 ALLOWED_DATABASES 白名单内")

    conn = pymysql.connect(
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
        tables: list[dict[str, Any]] = []
        with conn.cursor() as cur:
            cur.execute(
                "SELECT TABLE_NAME, TABLE_COMMENT FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA=%s AND TABLE_TYPE IN ('BASE TABLE', 'VIEW') ORDER BY TABLE_NAME",
                (target_db,),
            )
            for row in cur.fetchall():
                tbl_name = str(row["TABLE_NAME"])
                cur.execute(
                    "SELECT COLUMN_NAME, COLUMN_TYPE, COLUMN_KEY, COLUMN_COMMENT "
                    "FROM information_schema.COLUMNS "
                    "WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION",
                    (target_db, tbl_name),
                )
                cols = cur.fetchall()
                tables.append(
                    _normalize_table_entry(
                        {
                            "table_name": tbl_name,
                            "table_comment": row.get("TABLE_COMMENT") or "",
                            "columns": cols,
                        }
                    )
                )
        return {"database": target_db, "table_count": len(tables), "tables": tables}
    finally:
        conn.close()


def _infer_prefixes_and_pks(tables: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    prefix_counts: dict[str, int] = {}
    pk_set: list[str] = []
    for tbl in tables:
        name = str(tbl.get("table_name") or tbl.get("name") or "")
        match = _PREFIX_RE.match(name)
        if match:
            prefix = match.group(1)
            prefix_counts[prefix] = prefix_counts.get(prefix, 0) + 1
        for pk in tbl.get("pk_columns") or []:
            if pk and pk not in pk_set:
                pk_set.append(str(pk))
    prefixes = [p for p, cnt in sorted(prefix_counts.items(), key=lambda kv: (-kv[1], kv[0])) if cnt >= 2]
    return prefixes, (pk_set or ["id"])


def _build_policy_and_retrieval_yamls(
    *,
    project_id: str,
    db_enabled: bool,
) -> dict[str, dict[str, Any]]:
    return {
        "evidence_policy.yaml": {
            "source_priority": ["db", "doc", "golden_qa"] if db_enabled else ["doc", "golden_qa"],
            "db_authority_note": "涉及当前线上配置数值、限购、冷却与开关状态时，以只读数据库当前记录为准。",
            "doc_authority_note": "策划文档负责解释玩法机制、规则逻辑与历史设计背景。",
            "conflict_tolerance": 1e-6,
            "unit_scales": {},
            "currency_symbols": [],
            "refusal_phrases_strong": [],
            "refusal_phrases_weak": [],
            "golden_qa_require_scope_match": True,
        },
        "retrieval.yaml": {
            "embedding_model": "BAAI/bge-m3",
            "embedding_dim": 1024,
            "rerank_model": "BAAI/bge-reranker-v2-m3",
            "rerank_mode": "api",
            "top_k": 5,
            "refusal_top1_threshold": 0.30,
            "rerank_min_score": 0.03,
            "golden_qa_min_score": 0.85,
            "golden_qa_direct_return_threshold": 0.95,
            "prod_namespace": "prod",
            "advisory_lock_seed": project_id,
        },
        "glossary.yaml": {"domain_terms": [], "aliases": {}, "entity_types": []},
    }


def _build_default_yaml_files(
    *,
    project_id: str,
    display_name: str,
    db_enabled: bool,
    doc_dir: str,
    prefixes: list[str],
    pk_columns: list[str],
) -> dict[str, dict[str, Any]]:
    prefix_pattern = (
        rf"\b(?:{'|'.join(re.escape(p) for p in prefixes)})[a-z0-9_]+\b" if prefixes else ""
    )
    base_files: dict[str, dict[str, Any]] = {
        "manifest.yaml": {
            "project_id": project_id,
            "display_name": display_name,
            "pack_version": "0.1.0",
            "schema_version": "1.0",
            "environment": "dev",
            "db_enabled": db_enabled,
            "data_version": "V1.0",
            "description": f"{display_name} Project Pack（由 bootstrap_pack.py 初始化）",
        },
        "project.yaml": {
            "game_name": display_name,
            "genre": "generic",
            "language": "zh-CN",
            "currencies": [],
            "unit_conventions": {},
            "doc_source_dir": doc_dir,
            "eval_dataset_path": "eval_dataset.jsonl",
            "table_manifest_path": "TABLE_MANIFEST.json" if db_enabled else "",
            "prompt_context": f"当前项目为《{display_name}》，请仅基于检索到的文档与只读配置证据作答。",
            "anaphora_markers": ["它", "这个", "该系统", "上一条"],
        },
        "routing.yaml": {
            "table_name_pattern": prefix_pattern,
            "config_id_pattern": "",
            "table_prefixes": prefixes,
            "pk_columns": pk_columns,
            "numeric_keywords": ["价格", "冷却", "上限", "限购", "概率", "暴击", "倍率", "等级"],
            "db_trigger_keywords": ["配置表", "线上数值", "开关", "ID", "表里"] if db_enabled else [],
            "doc_only_keywords": ["背景", "机制", "玩法", "设计思路", "流程"],
        },
    }
    base_files.update(_build_policy_and_retrieval_yamls(project_id=project_id, db_enabled=db_enabled))
    return base_files


def _write_pack_files(
    *,
    pack_dir: Path,
    doc_dir: str,
    yaml_files: dict[str, dict[str, Any]],
    merged_manifest: dict[str, Any] | None,
    db_enabled: bool,
    dry_run: bool,
) -> tuple[list[str], list[str]]:
    created: list[str] = []
    preserved: list[str] = []
    if not dry_run:
        pack_dir.mkdir(parents=True, exist_ok=True)
        (pack_dir / doc_dir).mkdir(parents=True, exist_ok=True)

    for filename, payload in yaml_files.items():
        target = pack_dir / filename
        if target.exists():
            preserved.append(filename)
            continue
        created.append(filename)
        if not dry_run:
            target.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")

    manifest_path = pack_dir / "TABLE_MANIFEST.json"
    if merged_manifest is not None and db_enabled:
        existed_before = manifest_path.exists()
        if not dry_run:
            manifest_path.write_text(json.dumps(merged_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (preserved if existed_before else created).append("TABLE_MANIFEST.json")
    return created, preserved


def bootstrap_pack(
    *,
    project_id: str,
    display_name: str,
    pack_dir: Path,
    db_enabled: bool = False,
    doc_dir: str = "docs",
    scanned_manifest: dict[str, Any] | None = None,
    dry_run: bool = False,
) -> BootstrapResult:
    """幂等初始化或刷新 Project Pack（保留所有人工维护配置，输出结构化 Schema 差异）。"""
    clean_id = project_id.strip()
    if not _PROJECT_ID_RE.match(clean_id):
        raise ValueError(f"非法 project_id（需小写字母开头，仅含 a-z0-9_-）: {project_id}")

    manifest_path = pack_dir / "TABLE_MANIFEST.json"
    existing_manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else None
    merged_manifest = (
        merge_table_manifest(existing_manifest, scanned_manifest)
        if scanned_manifest is not None
        else existing_manifest
    )
    diff = compute_schema_diff(existing_manifest, merged_manifest) if scanned_manifest is not None else SchemaDiff()
    tables = (merged_manifest or {}).get("tables") or []
    prefixes, pk_columns = _infer_prefixes_and_pks(tables)
    yaml_files = _build_default_yaml_files(
        project_id=clean_id,
        display_name=display_name.strip() or clean_id,
        db_enabled=db_enabled,
        doc_dir=doc_dir,
        prefixes=prefixes,
        pk_columns=pk_columns,
    )
    created, preserved = _write_pack_files(
        pack_dir=pack_dir,
        doc_dir=doc_dir,
        yaml_files=yaml_files,
        merged_manifest=merged_manifest,
        db_enabled=db_enabled,
        dry_run=dry_run,
    )
    if not dry_run:
        load_required_project_context(str(pack_dir), base_dir=PROJECT_ROOT)

    return BootstrapResult(
        pack_dir=pack_dir,
        created_files=tuple(created),
        preserved_files=tuple(preserved),
        schema_diff=diff,
        table_count=len(tables),
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-id", required=True, help="项目唯一标识（如 my_game）")
    parser.add_argument("--display-name", default="", help="项目展示名")
    parser.add_argument("--pack-dir", default="", help="目标 Pack 目录（默认 packs/<project_id>）")
    parser.add_argument("--doc-dir", default="docs", help="文档子目录（默认 docs）")
    parser.add_argument("--db-enabled", action="store_true", help="启用只读配置库元数据扫描")
    parser.add_argument("--database", default="", help="只读扫描的目标 MySQL 库名")
    parser.add_argument("--from-manifest", default="", help="从已有 JSON 元数据文件离线导入/对比（不连库）")
    parser.add_argument("--dry-run", action="store_true", help="仅输出变更与 Schema 差异，不写入磁盘")
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = _parse_args()
    pack_dir = Path(args.pack_dir) if args.pack_dir else (PROJECT_ROOT / "packs" / args.project_id)
    scanned: dict[str, Any] | None = None
    if args.from_manifest:
        scanned = json.loads(Path(args.from_manifest).read_text(encoding="utf-8"))
    elif args.db_enabled:
        scanned = scan_mysql_readonly_metadata(args.database)

    result = bootstrap_pack(
        project_id=args.project_id,
        display_name=args.display_name or args.project_id,
        pack_dir=pack_dir,
        db_enabled=bool(args.db_enabled or scanned is not None),
        doc_dir=args.doc_dir,
        scanned_manifest=scanned,
        dry_run=args.dry_run,
    )
    summary = {
        "pack_dir": str(result.pack_dir),
        "created_files": list(result.created_files),
        "preserved_files": list(result.preserved_files),
        "table_count": result.table_count,
        "schema_diff": result.schema_diff.to_dict(),
    }
    sys.stdout.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
