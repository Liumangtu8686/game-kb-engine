"""PG 迁移验收公共工具：DSN 处理、表行数与内容校验、连接数观测、日志与结果记录。

安全约束：
- 严禁打印或写入报告任何密码 / API Key（DSN 一律脱敏输出）。
- 验收默认使用独立数据库 doc_rag_acceptance，不触碰业务库与本地数据文件。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import sys
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import psycopg
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
PKG_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = PKG_DIR / "fixtures"
REPORTS_DIR = PKG_DIR / "reports"
DEFAULT_ACCEPTANCE_DB = "doc_rag_acceptance"

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
if str(BASE_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(BASE_DIR / "scripts"))

APP_DATA_TABLES = ("golden_qa", "golden_qa_doc_links", "badcases", "eval_reports", "retrieval_configs")
ALL_TABLES = ("documents", "parent_chunks", *APP_DATA_TABLES)

# 内容校验只取业务列（排除 updated_at=NOW() 这类每次导入都会变化的列）。
_TABLE_PK = {
    "golden_qa": "qa_id",
    "golden_qa_doc_links": "qa_id, doc_id",
    "badcases": "badcase_id",
    "eval_reports": "run_id",
}
_TABLE_CONTENT_COLUMNS = {
    "golden_qa": "qa_id, question, verified_answer, reasoning_note, source_doc_id, is_stale, status, "
    "stale_reason, source_badcase_id, version",
    "golden_qa_doc_links": "qa_id, doc_id, bound_doc_hash",
    "badcases": "badcase_id, status, reason_tag, user_note, question, answer, trace_json::text, "
    "graduated_eval_id, graduated_golden_qa_id",
    "eval_reports": "run_id, status, mode, provider, model, summary_json::text, report_json::text",
}

_LOG_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"


def setup_logging(level: int = logging.INFO) -> None:
    """初始化控制台日志（重复调用安全）。"""
    root = logging.getLogger()
    if not any(isinstance(h, logging.StreamHandler) and h.formatter for h in root.handlers):
        logging.basicConfig(level=level, format=_LOG_FORMAT, stream=sys.stdout)
    for noisy in ("httpx", "httpcore", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    # 被测服务自身的 INFO 日志较密集，验收输出只保留其 WARNING 及以上。
    for service in ("llm_app", "retrieval_mcp"):
        logging.getLogger(service).setLevel(logging.WARNING)


def load_env_dsn() -> str:
    """读取项目 .env 中的 DATABASE_URL（显式环境变量优先）。"""
    load_dotenv(BASE_DIR / ".env", override=False, encoding="utf-8")
    return os.environ.get("DATABASE_URL", "").strip()


def replace_db_name(dsn: str, db_name: str) -> str:
    """把 DSN 指向的数据库名替换为 db_name，其余部分（账号、主机、端口）保持不变。"""
    parts = urlsplit(dsn)
    return urlunsplit((parts.scheme, parts.netloc, f"/{db_name}", parts.query, parts.fragment))


def db_name_of(dsn: str) -> str:
    """取 DSN 中的数据库名。"""
    return urlsplit(dsn).path.lstrip("/")


def mask_dsn(dsn: str) -> str:
    """脱敏 DSN：隐藏密码，仅用于日志与报告。"""
    parts = urlsplit(dsn)
    netloc = parts.netloc
    if "@" in netloc:
        userinfo, host = netloc.rsplit("@", 1)
        user = userinfo.split(":", 1)[0]
        netloc = f"{user}:***@{host}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def connect(dsn: str, *, autocommit: bool = False) -> psycopg.Connection[Any]:
    """建立到 PostgreSQL 的连接（失败时给出脱敏提示）。"""
    try:
        return psycopg.connect(dsn, connect_timeout=5, autocommit=autocommit)
    except Exception as exc:
        raise RuntimeError(f"连接 PostgreSQL 失败 dsn={mask_dsn(dsn)}: {exc}") from exc


def require_dsn() -> str:
    """获取业务库 DSN，未配置时直接终止。"""
    dsn = load_env_dsn()
    if not dsn:
        raise SystemExit("未配置 DATABASE_URL（请检查项目根目录 .env），验收终止。")
    return dsn


def acceptance_dsn() -> str:
    """验收库 DSN：与业务库同实例、同账号，仅数据库名不同。"""
    return replace_db_name(require_dsn(), DEFAULT_ACCEPTANCE_DB)


def table_counts(dsn: str, tables: tuple[str, ...] = ALL_TABLES) -> dict[str, int]:
    """统计各表行数。"""
    counts: dict[str, int] = {}
    with connect(dsn) as conn, conn.cursor() as cur:
        for table in tables:
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            counts[table] = int(cur.fetchone()[0])
    return counts


def table_checksums(dsn: str) -> dict[str, str]:
    """按主键顺序对业务列做整表 MD5，用于证明重复导入后内容完全一致（而不只是行数一致）。"""
    result: dict[str, str] = {}
    with connect(dsn) as conn, conn.cursor() as cur:
        for table, pk in _TABLE_PK.items():
            columns = _TABLE_CONTENT_COLUMNS[table]
            cur.execute(f"SELECT COALESCE(MD5(STRING_AGG(ROW({columns})::text, '|' ORDER BY {pk})), '') FROM {table}")
            result[table] = str(cur.fetchone()[0])
    return result


def pg_activity_count(dsn: str, db_name: str) -> int:
    """统计当前连接到 db_name 的会话数（观测本连接以外的客户端，不含本次探测连接）。"""
    with connect(replace_db_name(dsn, "postgres")) as conn, conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM pg_stat_activity WHERE datname = %s", (db_name,))
        return int(cur.fetchone()[0])


def file_digests(paths: list[Path]) -> dict[str, str]:
    """计算文件的 SHA-256（键为相对项目根目录的路径）。"""
    digests: dict[str, str] = {}
    for path in sorted(p for p in paths if p.is_file()):
        digests[path.relative_to(BASE_DIR).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return digests


def local_data_files() -> list[Path]:
    """导入脚本会读取的全部本地数据文件（用于“本地文件完好无损”校验）。"""
    candidates = [BASE_DIR / "parents.json", BASE_DIR / "index_manifest.json", BASE_DIR / "docs_meta.json"]
    for folder in (BASE_DIR / "data_store", BASE_DIR / "apps" / "workbench" / "eval_e2e_runs", BASE_DIR / "data"):
        if folder.is_dir():
            candidates.extend(p for p in folder.iterdir() if p.is_file() and p.suffix in {".json", ".jsonl"})
    return candidates


class CheckRecorder:
    """记录验收检查项并汇总，全部通过返回 True。"""

    def __init__(self, suite: str) -> None:
        self.suite = suite
        self.checks: list[dict[str, Any]] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        """记录一项检查并即时输出。"""
        self.checks.append({"name": name, "ok": bool(ok), "detail": detail})
        logging.getLogger("acceptance").log(logging.INFO if ok else logging.ERROR, "[%s] %s%s", "PASS" if ok else "FAIL", name, f" -> {detail}" if detail else "")
        return bool(ok)

    def equal(self, name: str, actual: Any, expected: Any) -> bool:
        """断言两者相等（不等时同时打印两边的值）。"""
        return self.check(name, actual == expected, "一致" if actual == expected else f"实际={actual!r} 期望={expected!r}")

    @property
    def passed(self) -> bool:
        return all(item["ok"] for item in self.checks)

    def summary_lines(self) -> list[str]:
        """输出汇总行。"""
        total = len(self.checks)
        failed = [item for item in self.checks if not item["ok"]]
        lines = [f"==== {self.suite}: {total - len(failed)}/{total} 项通过 ===="]
        lines.extend(f"  FAIL {item['name']} -> {item['detail']}" for item in failed)
        return lines

    def finish(self, payload: dict[str, Any] | None = None) -> bool:
        """打印汇总并落盘 JSON 报告，返回是否全部通过。"""
        for line in self.summary_lines():
            print(line)
        write_report(self.suite, {"passed": self.passed, "checks": self.checks, **(payload or {})})
        return self.passed


def write_report(name: str, payload: dict[str, Any]) -> Path:
    """把验收结果写入 reports/ 目录（时间戳文件名）。"""
    from datetime import datetime

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORTS_DIR / f"{name}_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logging.getLogger("acceptance").info("报告已写入 %s", path)
    return path
