"""准备验收数据库：建库 -> 导入真实本地数据 -> 清空业务表 -> 导入测试数据。

验收库默认为 doc_rag_acceptance（与业务库同实例、同账号、不同库名），全程不写业务库。
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
import subprocess
import sys
from typing import Any

from _common import (
    APP_DATA_TABLES,
    BASE_DIR,
    FIXTURES_DIR,
    ALL_TABLES,
    CheckRecorder,
    connect,
    db_name_of,
    mask_dsn,
    require_dsn,
    setup_logging,
    table_counts,
)

setup_logging()
logger = logging.getLogger("acceptance")


def ensure_acceptance_db(admin_dsn: str, acc_dsn: str) -> bool:
    """验收库不存在则创建；返回是否为新建。"""
    db_name = db_name_of(acc_dsn)
    with connect(admin_dsn, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
        exists = cur.fetchone() is not None
        if not exists:
            cur.execute(f'CREATE DATABASE "{db_name}"')
    logger.info("验收库 %s：%s", db_name, "已存在" if exists else "新建成功")
    return not exists


def run_import_cli(dsn: str, *extra_args: str) -> subprocess.CompletedProcess[str]:
    """以子进程方式运行真实的导入脚本（与人工执行命令完全一致）。"""
    cmd = [sys.executable, str(BASE_DIR / "scripts" / "migrate_json_to_pg.py"), "--dsn", dsn, *extra_args]
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(BASE_DIR))


def reset_app_data(acc_dsn: str) -> None:
    """清空验收库中的业务数据表（文档与父块保留，用于解析文档指纹）。"""
    with connect(acc_dsn, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("TRUNCATE TABLE golden_qa_doc_links, golden_qa, badcases, eval_reports, retrieval_configs")
    logger.info("验收库业务表已清空（documents / parent_chunks 保留）")


def import_fixtures(acc_dsn: str) -> dict[str, tuple[int, int]]:
    """把测试数据导入验收库（调用导入脚本的同一函数，root_dir 指向 fixtures）。"""
    from migrate_json_to_pg import run_migration

    report = run_migration(dsn=acc_dsn, root_dir=FIXTURES_DIR)
    logger.info("测试数据导入完成：%s", json.dumps(report, ensure_ascii=False))
    return report


def seed() -> str:
    """完整准备流程，返回验收库 DSN。"""
    from _common import DEFAULT_ACCEPTANCE_DB, replace_db_name

    admin_dsn = require_dsn()
    acc_dsn = replace_db_name(admin_dsn, DEFAULT_ACCEPTANCE_DB)
    logger.info("业务库（不写入）：%s", mask_dsn(admin_dsn))
    logger.info("验收库（写入）  ：%s", mask_dsn(acc_dsn))
    ensure_acceptance_db(admin_dsn, acc_dsn)

    proc = run_import_cli(acc_dsn)
    if proc.returncode != 0:
        raise SystemExit(f"真实本地数据导入失败（退出码 {proc.returncode}）：\n{proc.stderr[-1500:]}")
    real_counts = table_counts(acc_dsn)
    logger.info("真实本地数据导入成功：%s", json.dumps(real_counts, ensure_ascii=False))

    reset_app_data(acc_dsn)
    import_fixtures(acc_dsn)
    final_counts = table_counts(acc_dsn)
    logger.info("验收库就绪：%s", json.dumps(final_counts, ensure_ascii=False))
    return acc_dsn


if __name__ == "__main__":
    try:
        dsn = seed()
        counts = table_counts(dsn)
        manifest = json.loads((FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
        recorder = CheckRecorder("seed_acceptance_db")
        recorder.equal("golden_qa 行数 = 测试数据条数", counts["golden_qa"], manifest["golden_qa"])
        recorder.equal("badcases 行数 = 测试数据条数", counts["badcases"], manifest["badcases"])
        recorder.equal("eval_reports 行数 = 测试数据份数", counts["eval_reports"], manifest["eval_reports"])
        recorder.check("documents 已从真实本地数据导入", counts["documents"] > 0, f"documents={counts['documents']}")
        recorder.finish({"counts": counts, "tables": list(ALL_TABLES), "app_tables": list(APP_DATA_TABLES)})
        sys.exit(0 if recorder.passed else 1)
    except SystemExit:
        raise
    except Exception as exc:
        logger.error("准备验收库失败：%s", exc)
        sys.exit(2)
