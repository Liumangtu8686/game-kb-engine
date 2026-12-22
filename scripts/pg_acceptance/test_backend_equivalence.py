"""验收一：双后端切换与等价性。

同一份测试数据分别由 local 与 postgres 后端提供，通过真实 HTTP 路由访问同一组核心接口，
规范化后逐字段比较；并按 postgres -> local -> postgres -> local 顺序反复切换，验证可随时切回。
"""
from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any

import httpx

from _common import CheckRecorder, connect, setup_logging, table_counts
from _compare import deep_diff, normalize
from _harness import local_data_copy, open_stack

setup_logging()
logger = logging.getLogger("acceptance")

READ_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("查检索配置 GET /api/config/retrieval", "/api/config/retrieval"),
    ("拉评测报告列表 GET /api/eval/runs", "/api/eval/runs"),
    ("拉单份评测报告 GET /api/eval/runs/{id}", "/api/eval/runs/e2e_accpt_0001_fast_completed"),
    ("读 Badcase 列表 GET /api/feedback/badcases", "/api/feedback/badcases"),
    ("按状态筛选 Badcase GET /api/feedback/badcases?status=pending", "/api/feedback/badcases?status=pending"),
    ("读黄金错题本 GET /api/feedback/golden-qa", "/api/feedback/golden-qa"),
    ("不存在的报告（错误码一致）GET /api/eval/runs/not_exist", "/api/eval/runs/not_exist"),
)
SWITCH_ORDER = ("postgres", "local", "postgres", "local")

# 已知且可解释的差异：键为返回值中的路径，值为原因。除此之外任何差异都判为失败。
KNOWN_DIFFERENCES = {
    "$.updated_at": "检索配置的更新时间：local 读文件内记录的时间，PG 记录写入数据库的时间",
}

NEW_BADCASE = {
    "reason": "hallucination",
    "note": "验收写入路径测试",
    "answer": "验收写入的回答 [1]",
    "trace": {"request_id": "req_accpt_write", "mode": "fast", "original_query": "验收写入路径：这个问题答错了", "top1_score": 0.61},
}
NEW_GOLDEN_QA = {
    "question": "验收写入路径：新增一条错题",
    "verified_answer": "验收写入路径的标准答案",
    "reasoning_note": "等价性测试",
    "bound_docs": [],
}
GENERATED_FIELDS = ("badcase_id", "qa_id", "created_at", "updated_at")
WRITE_QA_QUESTION_PREFIX = "验收写入路径"


def _without_generated(payload: Any) -> Any:
    """去掉后端自动生成的字段（ID、时间戳），只比较业务内容。"""
    if isinstance(payload, dict):
        return {key: _without_generated(value) for key, value in payload.items() if key not in GENERATED_FIELDS}
    if isinstance(payload, list):
        return [_without_generated(item) for item in payload]
    return payload


async def _fetch_reads(client: httpx.AsyncClient) -> dict[str, tuple[int, Any]]:
    """请求全部只读接口，返回 {接口名: (状态码, JSON)}。"""
    results: dict[str, tuple[int, Any]] = {}
    for label, path in READ_ENDPOINTS:
        resp = await client.get(path)
        results[label] = (resp.status_code, resp.json())
    return results


def _compare_reads(recorder: CheckRecorder, local_result: dict, pg_result: dict) -> None:
    """逐接口比较 local 与 postgres 的只读结果。"""
    for label, (local_status, local_body) in local_result.items():
        pg_status, pg_body = pg_result[label]
        notes: list[str] = []
        diffs = deep_diff(local_body, pg_body, known=KNOWN_DIFFERENCES, notes=notes)
        ok = local_status == pg_status and not diffs
        recorder.check(label, ok, "一致" if ok else f"HTTP {local_status}/{pg_status}；" + "；".join(diffs[:5]))
        for note in notes:
            logger.info("  说明 -> %s", note)


def _record_write(recorder: CheckRecorder, label: str, local_resp, pg_resp) -> None:
    """比较一次写操作在两个后端的状态码与业务内容。"""
    diffs = deep_diff(_without_generated(local_resp.json()), _without_generated(pg_resp.json()))
    ok = local_resp.status_code == pg_resp.status_code == 200 and not diffs
    recorder.check(label, ok, "一致" if ok else f"HTTP {local_resp.status_code}/{pg_resp.status_code}；" + "；".join(diffs[:5]))


async def _write_path(recorder: CheckRecorder, local, pg) -> None:
    """两套后端执行相同的写操作并比较结果。"""
    _record_write(
        recorder, "写入路径一致：提交 Badcase POST /api/feedback/badcases",
        await local.post("/api/feedback/badcases", json=NEW_BADCASE),
        await pg.post("/api/feedback/badcases", json=NEW_BADCASE),
    )
    _record_write(
        recorder, "写入路径一致：新增黄金错题 POST /api/feedback/golden-qa",
        await local.post("/api/feedback/golden-qa", json=NEW_GOLDEN_QA),
        await pg.post("/api/feedback/golden-qa", json=NEW_GOLDEN_QA),
    )
    local_total = (await local.get("/api/feedback/badcases")).json()["total"]
    pg_total = (await pg.get("/api/feedback/badcases")).json()["total"]
    recorder.check("写入后可读回：Badcase 总数两边都 +1", local_total == pg_total == 8, f"local={local_total} postgres={pg_total}")
    await _write_config(recorder, local, pg)


async def _write_config(recorder: CheckRecorder, local, pg) -> None:
    """两边把检索配置改成同一个值，比较读回结果，最后还原。"""
    original = (await pg.get("/api/config/retrieval")).json()
    for client in (local, pg):
        (await client.put("/api/config/retrieval", json={**original, "top_k": 7})).raise_for_status()
    local_cfg = normalize((await local.get("/api/config/retrieval")).json())
    pg_cfg = normalize((await pg.get("/api/config/retrieval")).json())
    diffs = deep_diff(local_cfg, pg_cfg, known=KNOWN_DIFFERENCES)
    recorder.check(
        "写入路径一致：修改检索配置 PUT /api/config/retrieval（top_k=7）",
        not diffs and pg_cfg["top_k"] == 7,
        "一致" if not diffs else "；".join(diffs[:5]),
    )
    restore_body = {key: value for key, value in original.items() if key != "updated_at"}
    for client in (local, pg):
        (await client.put("/api/config/retrieval", json=restore_body)).raise_for_status()
    restored = (await pg.get("/api/config/retrieval")).json()
    recorder.equal("恢复现场：检索配置 top_k 还原", restored["top_k"], original["top_k"])


def _fixture_lines(*parts: str) -> list[str]:
    """读取 fixtures/ 中一个文本文件的行。"""
    from _common import FIXTURES_DIR

    return (FIXTURES_DIR.joinpath(*parts)).read_text(encoding="utf-8").splitlines()


def _cleanup_pg(acc_dsn: str) -> None:
    """删除写入路径测试在 PG 中产生的记录，恢复到测试数据初始状态。"""
    with connect(acc_dsn, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM golden_qa_doc_links WHERE qa_id IN (SELECT qa_id FROM golden_qa WHERE question LIKE %s)", (f"{WRITE_QA_QUESTION_PREFIX}%",))
        cur.execute("DELETE FROM golden_qa WHERE question LIKE %s", (f"{WRITE_QA_QUESTION_PREFIX}%",))
        cur.execute("DELETE FROM badcases WHERE user_note = %s", (NEW_BADCASE["note"],))


async def run(acc_dsn: str) -> bool:
    """执行验收一，返回是否全部通过。"""
    recorder = CheckRecorder("test_backend_equivalence")
    history: list[tuple[str, dict]] = []
    try:
        with local_data_copy() as local_root:
            for round_idx, backend in enumerate(SWITCH_ORDER, start=1):
                async with open_stack(backend, acc_dsn, local_root) as stack:
                    history.append((backend, await _fetch_reads(stack.client)))
                logger.info("第 %d 轮切换到 %s：%d 个只读接口请求完成", round_idx, backend, len(READ_ENDPOINTS))
            by_round = [result for _, result in history]
            recorder.check("反复切换 4 轮（postgres -> local -> postgres -> local）服务均可启动", True)
            _compare_reads(recorder, by_round[1], by_round[0])
            recorder.check("两次 postgres 的结果完全相同", by_round[0] == by_round[2], "一致")
            recorder.check("两次 local 的结果完全相同（切换后可随时切回）", by_round[1] == by_round[3], "一致")
            async with open_stack("local", acc_dsn, local_root) as local, open_stack("postgres", acc_dsn) as pg:
                await _write_path(recorder, local.client, pg.client)
    finally:
        _cleanup_pg(acc_dsn)
    fixture_badcases = sum(1 for line in _fixture_lines("data_store", "badcases.jsonl") if line.strip())
    fixture_golden = sum(1 for line in _fixture_lines("data_store", "golden_qa.jsonl") if line.strip())
    recorder.check("写入测试没有改动 fixtures/ 目录中的测试数据", (fixture_badcases, fixture_golden) == (7, 5), f"badcases={fixture_badcases} golden_qa={fixture_golden}")
    after = await asyncio.to_thread(table_counts, acc_dsn, ("golden_qa", "badcases"))
    recorder.equal("恢复现场：PG 黄金错题回到测试数据初始条数", after["golden_qa"], 5)
    recorder.equal("恢复现场：PG Badcase 回到测试数据初始条数", after["badcases"], 7)
    return recorder.finish({"endpoints": [label for label, _ in READ_ENDPOINTS], "known_differences": KNOWN_DIFFERENCES})


if __name__ == "__main__":
    from _common import acceptance_dsn

    sys.exit(0 if asyncio.run(run(acceptance_dsn())) else 1)
