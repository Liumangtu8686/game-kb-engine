"""幂等无损迁移脚本：将本地 JSON/JSONL 资产导入 PostgreSQL 并做一致性校验。

红线约束：
- 仅只读读取本地文件，严禁删除、清空或修改任何本地数据文件。
- 严禁打印或落盘 DATABASE_URL 中的密码及任何 API Key。
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
import psycopg
from psycopg.types.json import Jsonb

logger = logging.getLogger("migrate_json_to_pg")

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMA_SQL = BASE_DIR / "sql" / "001_init_pg.sql"
DOC_PARENT_SUFFIX = "#DOC"
_CORE_PARENT_KEYS = frozenset({"parent_id", "doc_id", "level", "heading_path", "text", "char_len", "content_hash"})


@dataclass(frozen=True)
class LocalDatasetSnapshot:
    """从本地磁盘只读加载的待迁移快照。"""

    documents: dict[str, dict[str, Any]]
    parents: dict[str, dict[str, Any]]
    retrieval_config: dict[str, Any] | None
    golden_qa: list[dict[str, Any]]
    badcases: list[dict[str, Any]]
    eval_reports: list[dict[str, Any]]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _read_json_if_exists(path: Path) -> Any | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl_if_exists(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    items: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped:
            items.append(json.loads(stripped))
    return items


def _sanitize_eval_report(raw: dict[str, Any]) -> dict[str, Any]:
    cleaned = dict(raw)
    for key in ("llm_config_safe", "judge_config_safe"):
        val = cleaned.get(key)
        if isinstance(val, dict):
            copied = dict(val)
            copied.pop("api_key", None)
            cleaned[key] = copied
    return cleaned


def _sanitize_badcase(raw: dict[str, Any]) -> dict[str, Any]:
    cleaned = dict(raw)
    trace = cleaned.get("trace")
    if isinstance(trace, dict):
        trace_copy = dict(trace)
        cfg = trace_copy.get("model_config_safe")
        if isinstance(cfg, dict):
            cfg_copy = dict(cfg)
            cfg_copy["api_key"] = ""
            trace_copy["model_config_safe"] = cfg_copy
        cleaned["trace"] = trace_copy
    return cleaned


def _collect_documents(
    parents: dict[str, dict[str, Any]],
    docs_meta: dict[str, Any],
    manifest: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    docs: dict[str, dict[str, Any]] = {}
    manifest_docs = manifest.get("docs", {}) if isinstance(manifest, dict) else {}
    for parent_id, node in parents.items():
        doc_id = str(node.get("doc_id") or "")
        if not doc_id:
            continue
        is_doc_root = parent_id == f"{doc_id}{DOC_PARENT_SUFFIX}" or int(node.get("level", 0)) == 0
        if doc_id not in docs or is_doc_root:
            meta = docs_meta.get(doc_id, {}) if isinstance(docs_meta, dict) else {}
            m_info = manifest_docs.get(doc_id, {}) if isinstance(manifest_docs, dict) else {}
            docs[doc_id] = {
                "doc_id": doc_id,
                "rel_path": str(m_info.get("rel_path") or meta.get("rel_path") or f"data/{doc_id}"),
                "doc_hash": str(node.get("content_hash") or m_info.get("doc_hash") or ""),
                "status": str(meta.get("doc_status") or "active"),
                "version": str(meta.get("version") or ""),
                "system_module": str(meta.get("system_module") or ""),
                "frontmatter": meta if isinstance(meta, dict) else {},
            }
    return docs


def load_local_snapshot(root_dir: Path = BASE_DIR) -> LocalDatasetSnapshot:
    """只读扫描本地 JSON/JSONL 资产并构造迁移快照。"""
    parents_raw = _read_json_if_exists(root_dir / "parents.json")
    parents: dict[str, dict[str, Any]] = parents_raw if isinstance(parents_raw, dict) else {}
    docs_meta = _read_json_if_exists(root_dir / "data" / "docs_meta.json") or _read_json_if_exists(
        root_dir / "docs_meta.json"
    ) or {}
    manifest = _read_json_if_exists(root_dir / "index_manifest.json") or {}
    documents = _collect_documents(parents, docs_meta, manifest)

    data_store = root_dir / "data_store"
    retrieval_cfg = _read_json_if_exists(data_store / "retrieval_config.json")
    golden_qa = _read_jsonl_if_exists(data_store / "golden_qa.jsonl")
    badcases = [_sanitize_badcase(r) for r in _read_jsonl_if_exists(data_store / "badcases.jsonl")]

    eval_reports: list[dict[str, Any]] = []
    runs_dir = root_dir / "llm_app" / "eval_e2e_runs"
    if runs_dir.exists():
        for path in sorted(runs_dir.glob("*.json")):
            if path.name.endswith(".tmp") or path.name.endswith(".bak"):
                continue
            parsed = _read_json_if_exists(path)
            if isinstance(parsed, dict) and parsed.get("run_id"):
                eval_reports.append(_sanitize_eval_report(parsed))

    return LocalDatasetSnapshot(
        documents=documents,
        parents=parents,
        retrieval_config=retrieval_cfg if isinstance(retrieval_cfg, dict) else None,
        golden_qa=golden_qa,
        badcases=badcases,
        eval_reports=eval_reports,
    )


def _apply_schema(cur: Any, schema_sql_path: Path) -> None:
    sql_text = schema_sql_path.read_text(encoding="utf-8")
    cur.execute(sql_text)


def _upsert_documents_and_parents(cur: Any, snap: LocalDatasetSnapshot) -> None:
    for doc in snap.documents.values():
        cur.execute(
            """
            INSERT INTO documents (doc_id, rel_path, doc_hash, status, version, system_module, frontmatter, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (doc_id) DO UPDATE SET
                rel_path = EXCLUDED.rel_path,
                doc_hash = EXCLUDED.doc_hash,
                status = EXCLUDED.status,
                version = EXCLUDED.version,
                system_module = EXCLUDED.system_module,
                frontmatter = EXCLUDED.frontmatter,
                updated_at = NOW()
            """,
            (
                doc["doc_id"],
                doc["rel_path"],
                doc["doc_hash"],
                doc["status"],
                doc["version"],
                doc["system_module"],
                Jsonb(doc["frontmatter"]),
            ),
        )

    for parent_id, node in snap.parents.items():
        text = str(node.get("text") or node.get("content") or "")
        extra = {k: v for k, v in node.items() if k not in _CORE_PARENT_KEYS}
        cur.execute(
            """
            INSERT INTO parent_chunks (parent_id, doc_id, level, heading_path, content, char_len, content_hash, extra_meta)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (parent_id) DO UPDATE SET
                doc_id = EXCLUDED.doc_id,
                level = EXCLUDED.level,
                heading_path = EXCLUDED.heading_path,
                content = EXCLUDED.content,
                char_len = EXCLUDED.char_len,
                content_hash = EXCLUDED.content_hash,
                extra_meta = EXCLUDED.extra_meta
            """,
            (
                str(parent_id),
                str(node.get("doc_id") or ""),
                int(node.get("level", 0)),
                str(node.get("heading_path") or ""),
                text,
                int(node.get("char_len", len(text))),
                str(node.get("content_hash") or ""),
                Jsonb(extra),
            ),
        )


def _upsert_configs_and_qa(cur: Any, snap: LocalDatasetSnapshot) -> None:
    if snap.retrieval_config is not None:
        cur.execute(
            """
            INSERT INTO retrieval_configs (config_key, payload_json, updated_at)
            VALUES ('default', %s, NOW())
            ON CONFLICT (config_key) DO UPDATE SET
                payload_json = EXCLUDED.payload_json,
                updated_at = NOW()
            """,
            (Jsonb(snap.retrieval_config),),
        )

    for qa in snap.golden_qa:
        bound_docs = qa.get("bound_docs") or []
        source_doc_id = str(qa.get("source_doc_id") or (bound_docs[0]["doc_id"] if bound_docs else ""))
        status_val = str(qa.get("status") or "active")
        is_stale = bool(qa.get("is_stale", status_val == "stale"))
        cur.execute(
            """
            INSERT INTO golden_qa (
                qa_id, question, verified_answer, reasoning_note, source_doc_id,
                is_stale, status, stale_reason, source_badcase_id, version, created_at, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (qa_id) DO UPDATE SET
                question = EXCLUDED.question,
                verified_answer = EXCLUDED.verified_answer,
                reasoning_note = EXCLUDED.reasoning_note,
                source_doc_id = EXCLUDED.source_doc_id,
                is_stale = EXCLUDED.is_stale,
                status = EXCLUDED.status,
                stale_reason = EXCLUDED.stale_reason,
                source_badcase_id = EXCLUDED.source_badcase_id,
                updated_at = EXCLUDED.updated_at
            """,
            (
                str(qa["qa_id"]),
                str(qa.get("question") or ""),
                str(qa.get("verified_answer") or ""),
                str(qa.get("reasoning_note") or ""),
                source_doc_id,
                is_stale,
                status_val,
                str(qa.get("stale_reason") or ""),
                str(qa.get("source_badcase_id") or ""),
                int(qa.get("version", 1)),
                qa.get("created_at") or _utc_now(),
                qa.get("updated_at") or _utc_now(),
            ),
        )
        for ref in bound_docs:
            cur.execute(
                """
                INSERT INTO golden_qa_doc_links (qa_id, doc_id, bound_doc_hash)
                VALUES (%s, %s, %s)
                ON CONFLICT (qa_id, doc_id) DO UPDATE SET bound_doc_hash = EXCLUDED.bound_doc_hash
                """,
                (str(qa["qa_id"]), str(ref.get("doc_id") or ""), str(ref.get("doc_hash") or "")),
            )


def _upsert_badcases_and_evals(cur: Any, snap: LocalDatasetSnapshot) -> None:
    for bc in snap.badcases:
        trace = bc.get("trace") if isinstance(bc.get("trace"), dict) else {}
        cur.execute(
            """
            INSERT INTO badcases (
                badcase_id, status, reason_tag, user_note, question, answer,
                trace_json, graduated_eval_id, graduated_golden_qa_id, created_at, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (badcase_id) DO UPDATE SET
                status = EXCLUDED.status,
                reason_tag = EXCLUDED.reason_tag,
                user_note = EXCLUDED.user_note,
                question = EXCLUDED.question,
                answer = EXCLUDED.answer,
                trace_json = EXCLUDED.trace_json,
                graduated_eval_id = EXCLUDED.graduated_eval_id,
                graduated_golden_qa_id = EXCLUDED.graduated_golden_qa_id,
                updated_at = EXCLUDED.updated_at
            """,
            (
                str(bc["badcase_id"]),
                str(bc.get("status") or "pending"),
                str(bc.get("reason") or "other"),
                str(bc.get("note") or ""),
                str(trace.get("original_query") or ""),
                str(bc.get("answer") or ""),
                Jsonb(trace),
                str(bc.get("graduated_eval_id") or ""),
                str(bc.get("graduated_golden_qa_id") or ""),
                bc.get("created_at") or _utc_now(),
                bc.get("updated_at") or _utc_now(),
            ),
        )

    for rep in snap.eval_reports:
        llm_cfg = rep.get("llm_config_safe") if isinstance(rep.get("llm_config_safe"), dict) else {}
        summary = rep.get("summary") if isinstance(rep.get("summary"), dict) else {}
        cur.execute(
            """
            INSERT INTO eval_reports (
                run_id, status, mode, provider, model, summary_json, report_json, created_at, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (run_id) DO UPDATE SET
                status = EXCLUDED.status,
                mode = EXCLUDED.mode,
                provider = EXCLUDED.provider,
                model = EXCLUDED.model,
                summary_json = EXCLUDED.summary_json,
                report_json = EXCLUDED.report_json,
                updated_at = EXCLUDED.updated_at
            """,
            (
                str(rep["run_id"]),
                str(rep.get("status") or "completed"),
                str(rep.get("mode") or "fast"),
                str(llm_cfg.get("provider") or ""),
                str(llm_cfg.get("model") or ""),
                Jsonb(summary),
                Jsonb(rep),
                rep.get("created_at") or _utc_now(),
                rep.get("updated_at") or _utc_now(),
            ),
        )


def verify_migration(conn: Any, snap: LocalDatasetSnapshot) -> dict[str, tuple[int, int]]:
    """核对 PG 各表记录数与本地快照是否一致，并返回 {table: (expected, actual)}。"""
    checks = {
        "documents": len(snap.documents),
        "parent_chunks": len(snap.parents),
        "retrieval_configs": 1 if snap.retrieval_config is not None else 0,
        "golden_qa": len(snap.golden_qa),
        "badcases": len(snap.badcases),
        "eval_reports": len(snap.eval_reports),
    }
    report: dict[str, tuple[int, int]] = {}
    with conn.cursor() as cur:
        for table, expected in checks.items():
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            actual = int(cur.fetchone()[0])
            report[table] = (expected, actual)
            if actual < expected:
                raise RuntimeError(f"表 {table} 行数不一致: expected>={expected}, actual={actual}")
    return report


def run_migration(
    dsn: str,
    root_dir: Path = BASE_DIR,
    schema_sql_path: Path = DEFAULT_SCHEMA_SQL,
    dry_run: bool = False,
    verify_only: bool = False,
) -> dict[str, tuple[int, int]]:
    """执行幂等迁移或校验。"""
    snap = load_local_snapshot(root_dir)
    logger.info(
        "Local snapshot loaded: documents=%d parents=%d retrieval_config=%d golden_qa=%d badcases=%d eval_reports=%d",
        len(snap.documents),
        len(snap.parents),
        1 if snap.retrieval_config is not None else 0,
        len(snap.golden_qa),
        len(snap.badcases),
        len(snap.eval_reports),
    )
    if dry_run:
        return {
            "documents": (len(snap.documents), 0),
            "parent_chunks": (len(snap.parents), 0),
            "retrieval_configs": (1 if snap.retrieval_config is not None else 0, 0),
            "golden_qa": (len(snap.golden_qa), 0),
            "badcases": (len(snap.badcases), 0),
            "eval_reports": (len(snap.eval_reports), 0),
        }

    if not dsn.strip():
        raise ValueError("必须提供 DATABASE_URL（环境变量或 --dsn）")

    with psycopg.connect(dsn, connect_timeout=5) as conn:
        if not verify_only:
            with conn.cursor() as cur:
                _apply_schema(cur, schema_sql_path)
                _upsert_documents_and_parents(cur, snap)
                _upsert_configs_and_qa(cur, snap)
                _upsert_badcases_and_evals(cur, snap)
            conn.commit()
        report = verify_migration(conn, snap)
    logger.info("Migration verification PASSED: %s", report)
    return report


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    load_dotenv(BASE_DIR / ".env", override=False, encoding="utf-8")
    parser = argparse.ArgumentParser(description="幂等迁移本地 JSON/JSONL 数据到 PostgreSQL")
    parser.add_argument("--dsn", default=os.environ.get("DATABASE_URL", ""))
    parser.add_argument("--dry-run", action="store_true", help="仅统计本地快照，不连接数据库")
    parser.add_argument("--verify-only", action="store_true", help="仅校验 PG 表行数与本地快照一致性")
    args = parser.parse_args()
    run_migration(dsn=args.dsn, dry_run=args.dry_run, verify_only=args.verify_only)


if __name__ == "__main__":
    main()
