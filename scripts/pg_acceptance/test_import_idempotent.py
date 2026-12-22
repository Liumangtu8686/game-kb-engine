"""验收二：导入脚本幂等性。

连续执行两次导入，确认 golden_qa / badcases / eval_reports 等表的行数与内容都不变，
且导入脚本读取的本地数据文件（含测试数据）完好无损。
"""
from __future__ import annotations

import logging
import sys

from _common import (
    FIXTURES_DIR,
    CheckRecorder,
    file_digests,
    local_data_files,
    setup_logging,
    table_checksums,
    table_counts,
)
from seed_acceptance_db import import_fixtures, reset_app_data, run_import_cli

setup_logging()
logger = logging.getLogger("acceptance")

IDEMPOTENT_TABLES = ("golden_qa", "golden_qa_doc_links", "badcases", "eval_reports")


def _describe(counts: dict[str, int]) -> str:
    return " ".join(f"{table}={counts[table]}" for table in IDEMPOTENT_TABLES)


def _check_stable(recorder: CheckRecorder, stage: str, first: dict, second: dict) -> None:
    """断言一组表的行数与内容校验和在两次执行之间保持不变。"""
    for table in IDEMPOTENT_TABLES:
        recorder.equal(f"{stage}：{table} 行数不变（没有翻倍）", second["counts"][table], first["counts"][table])
        recorder.equal(f"{stage}：{table} 内容校验和不变", second["sums"][table], first["sums"][table])


def _snapshot(acc_dsn: str) -> dict:
    """记录当前验收库业务表的行数与内容校验和。"""
    return {"counts": table_counts(acc_dsn, IDEMPOTENT_TABLES), "sums": table_checksums(acc_dsn)}


def _fixture_phase(acc_dsn: str, recorder: CheckRecorder) -> dict:
    """测试数据连续导入两次；返回第一次导入后的快照（即测试数据的基准状态）。"""
    from migrate_json_to_pg import run_migration

    run_migration(dsn=acc_dsn, root_dir=FIXTURES_DIR)
    first = _snapshot(acc_dsn)
    logger.info("测试数据第 1 次导入后：%s", _describe(first["counts"]))
    run_migration(dsn=acc_dsn, root_dir=FIXTURES_DIR)
    second = _snapshot(acc_dsn)
    logger.info("测试数据第 2 次导入后：%s", _describe(second["counts"]))
    _check_stable(recorder, "测试数据连续导入两次", first, second)
    recorder.equal("测试数据导入后 golden_qa 行数等于测试数据条数", second["counts"]["golden_qa"], 5)
    recorder.equal("测试数据导入后 badcases 行数等于测试数据条数", second["counts"]["badcases"], 7)
    recorder.equal("测试数据导入后 eval_reports 行数等于测试数据份数", second["counts"]["eval_reports"], 3)
    return first


def _real_cli_phase(acc_dsn: str, recorder: CheckRecorder) -> None:
    """用命令行连续两次导入真实本地数据（与人工执行命令完全一致）。"""
    snapshots = []
    for round_idx in (1, 2):
        proc = run_import_cli(acc_dsn)
        tail = (proc.stderr or proc.stdout)[-200:].strip()
        recorder.check(f"第 {round_idx} 次命令行导入真实本地数据成功（退出码 0）", proc.returncode == 0, tail)
        snapshots.append(_snapshot(acc_dsn))
        logger.info("命令行第 %d 次导入后：%s", round_idx, _describe(snapshots[-1]["counts"]))
    # --verify-only 只会拿“真实本地数据”核对，因此必须放在真实数据导入之后执行。
    proc = run_import_cli(acc_dsn, "--verify-only")
    recorder.check("真实导入脚本 --verify-only 自检通过（退出码 0）", proc.returncode == 0, (proc.stderr or proc.stdout)[-200:].strip())
    _check_stable(recorder, "命令行连续导入真实数据两次", snapshots[0], snapshots[1])
    recorder.equal(
        "命令行导入真实数据后 eval_reports = 测试数据 3 份 + 真实报告 6 份",
        snapshots[1]["counts"]["eval_reports"],
        9,
    )


def run(acc_dsn: str) -> bool:
    """执行验收二，返回是否全部通过。"""
    recorder = CheckRecorder("test_import_idempotent")
    files_before = file_digests(local_data_files())
    baseline = _fixture_phase(acc_dsn, recorder)
    _real_cli_phase(acc_dsn, recorder)

    files_after = file_digests(local_data_files())
    changed = sorted(set(files_before) ^ set(files_after)) + sorted(k for k in files_before if files_before.get(k) != files_after.get(k))
    recorder.check(
        f"导入脚本读取的 {len(files_before)} 个本地数据文件全部完好（内容未变、无新增、无缺失）",
        not changed,
        "一致" if not changed else f"发生变化的文件: {changed}",
    )

    reset_app_data(acc_dsn)
    import_fixtures(acc_dsn)
    _check_stable(recorder, "恢复现场", baseline, _snapshot(acc_dsn))
    return recorder.finish({"baseline": baseline["counts"], "local_files_checked": len(files_before)})


if __name__ == "__main__":
    from _common import acceptance_dsn

    sys.exit(0 if run(acceptance_dsn()) else 1)
