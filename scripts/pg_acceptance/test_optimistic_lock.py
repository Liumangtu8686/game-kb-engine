"""验收三（上）：并发与乐观锁。

1. 携带旧 version 更新同一条黄金错题 -> 必须返回 409 冲突，且数据不被静默覆盖。
2. 多个请求携带同一 version 并发更新 -> 只有一个成功，其余全部 409。
3. 模拟“后台任务标过期”把 version 推进后，人工按旧 version 提交 -> 409。
4. retrieval_mcp 的只读连接池在数据库层面禁止写入。
"""
from __future__ import annotations

import asyncio
import logging
import sys
from typing import Any

from _common import CheckRecorder, connect, setup_logging
from _harness import open_stack

setup_logging()
logger = logging.getLogger("acceptance")

CONCURRENT_WRITERS = 10
CONFLICT_CODE = "optimistic_lock_conflict"
RACE_QA_ID = "gqa_accpt_005"


def _item_of(payload: dict[str, Any], qa_id: str) -> dict[str, Any]:
    return next(item for item in payload["items"] if item["qa_id"] == qa_id)


async def _create_qa(client, suffix: str) -> dict[str, Any]:
    resp = await client.post(
        "/api/feedback/golden-qa",
        json={"question": f"验收乐观锁测试 {suffix}", "verified_answer": "初始答案", "bound_docs": []},
    )
    resp.raise_for_status()
    return resp.json()


async def _patch(client, qa_id: str, answer: str, version: int | None):
    body: dict[str, Any] = {"verified_answer": answer}
    if version is not None:
        body["expected_version"] = version
    return await client.patch(f"/api/feedback/golden-qa/{qa_id}", json=body)


async def _stale_version(recorder: CheckRecorder, client) -> str:
    """旧 version 提交被拒绝，数据保持为上一次成功的写入。"""
    created = await _create_qa(client, "旧版本")
    qa_id = created["qa_id"]
    recorder.equal("新建错题的 version 为 1", created["version"], 1)

    ok = await _patch(client, qa_id, "第一次修改", 1)
    recorder.check("携带正确 version=1 的更新成功", ok.status_code == 200, f"HTTP {ok.status_code}")
    recorder.equal("更新成功后 version 递增为 2", ok.json()["version"], 2)

    stale = await _patch(client, qa_id, "用过期版本提交的修改", 1)
    recorder.check("携带旧 version=1 再次更新被拒绝（HTTP 409）", stale.status_code == 409, f"HTTP {stale.status_code}")
    recorder.equal("冲突响应的错误码为 optimistic_lock_conflict", stale.json().get("code"), CONFLICT_CODE)

    current = _item_of((await client.get("/api/feedback/golden-qa")).json(), qa_id)
    recorder.equal("冲突后答案未被静默覆盖", current["verified_answer"], "第一次修改")
    recorder.equal("冲突后 version 仍为 2", current["version"], 2)
    return qa_id


async def _concurrent_writers(recorder: CheckRecorder, client, qa_id: str) -> None:
    """10 个请求同时用 version=2 提交不同答案，只有一个成功。"""
    responses = await asyncio.gather(*(_patch(client, qa_id, f"并发写入 {idx}", 2) for idx in range(CONCURRENT_WRITERS)))
    successes = [resp for resp in responses if resp.status_code == 200]
    conflicts = [resp for resp in responses if resp.status_code == 409]
    recorder.equal(f"{CONCURRENT_WRITERS} 个并发更新中成功的数量", len(successes), 1)
    recorder.equal(f"{CONCURRENT_WRITERS} 个并发更新中返回 409 的数量", len(conflicts), CONCURRENT_WRITERS - 1)
    recorder.check("并发更新没有出现 409 以外的失败", len(successes) + len(conflicts) == CONCURRENT_WRITERS, f"其他状态码 {[r.status_code for r in responses if r not in successes and r not in conflicts]}")
    recorder.equal("并发更新后 version 只前进 1 步", _item_of((await client.get("/api/feedback/golden-qa")).json(), qa_id)["version"], 3)


async def _background_bump(recorder: CheckRecorder, acc_dsn: str, client, qa_id: str) -> None:
    """模拟后台任务按“文档变更标过期”契约推进 version，随后人工按旧 version 提交。"""
    with connect(acc_dsn, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE golden_qa SET is_stale = TRUE, status = 'stale',
                stale_reason = 'source_doc_changed', version = version + 1, updated_at = NOW()
            WHERE qa_id = %s AND is_stale = FALSE
            """,
            (qa_id,),
        )
        recorder.equal("模拟后台标过期：受影响行数", cur.rowcount, 1)

    stale = await _patch(client, qa_id, "人工按旧版本提交", 3)
    recorder.check("后台已推进 version 后，人工按旧 version=3 提交被拒绝（HTTP 409）", stale.status_code == 409, f"HTTP {stale.status_code}")
    fresh = await _patch(client, qa_id, "人工按最新版本复核", 4)
    recorder.check("刷新后按最新 version=4 提交成功", fresh.status_code == 200, f"HTTP {fresh.status_code}")
    recorder.equal("人工复核后 version 为 5", fresh.json()["version"], 5)


async def _optional_version(recorder: CheckRecorder, client) -> str:
    """不带 expected_version 的更新：当前设计不校验版本（最后写入者生效），前端始终会携带 version。"""
    created = await _create_qa(client, "不带版本")
    resp = await _patch(client, created["qa_id"], "不带版本的修改", None)
    recorder.check("不带 expected_version 的更新成功（当前设计不校验版本）", resp.status_code == 200, f"HTTP {resp.status_code}")
    recorder.equal("不带版本更新后 version 仍递增", resp.json()["version"], 2)
    return created["qa_id"]


async def _not_found(recorder: CheckRecorder, client) -> None:
    resp = await _patch(client, "gqa_not_exist", "x", 1)
    recorder.check("更新不存在的错题返回 404", resp.status_code == 404, f"HTTP {resp.status_code}")
    recorder.equal("不存在的错误码为 golden_qa_not_found", resp.json().get("code"), "golden_qa_not_found")


def _two_connection_race(acc_dsn: str) -> tuple[int, int]:
    """两个连接先各自读到同一 version，再先后按该 version 更新，返回各自受影响的行数。

    第二个连接读到的版本在提交前已被第一个连接推进，这正是乐观锁要拦截的“静默覆盖”场景。
    """
    with connect(acc_dsn) as conn_a, connect(acc_dsn) as conn_b:
        with conn_a.cursor() as cur_a, conn_b.cursor() as cur_b:
            cur_a.execute("SELECT version FROM golden_qa WHERE qa_id = %s", (RACE_QA_ID,))
            cur_b.execute("SELECT version FROM golden_qa WHERE qa_id = %s", (RACE_QA_ID,))
            version_a, version_b = int(cur_a.fetchone()[0]), int(cur_b.fetchone()[0])
        assert version_a == version_b, "两个连接应读到同一版本"
        sql = "UPDATE golden_qa SET version = version + 1 WHERE qa_id = %s AND version = %s"
        with conn_a.cursor() as cur_a:
            cur_a.execute(sql, (RACE_QA_ID, version_a))
            affected_a = cur_a.rowcount
        conn_a.commit()
        with conn_b.cursor() as cur_b:
            cur_b.execute(sql, (RACE_QA_ID, version_b))
            affected_b = cur_b.rowcount
        conn_b.commit()
    return affected_a, affected_b


def _read_only_enforced(acc_dsn: str) -> str:
    """用 retrieval_mcp 的只读连接池尝试写入，返回错误类型名（未抛错则返回空串）。"""
    from engine.retrieval.retrieval_mcp.pg_pool import ReadOnlyPGPool

    pool = ReadOnlyPGPool(dsn=acc_dsn, min_size=1, max_size=1, connect_timeout=5)
    try:
        with pool.connection() as conn:
            conn.execute("UPDATE golden_qa SET reasoning_note = reasoning_note WHERE qa_id = %s", (RACE_QA_ID,))
        return ""
    except Exception as exc:
        return type(exc).__name__
    finally:
        pool.close()


async def run(acc_dsn: str) -> bool:
    """执行验收三（上），返回是否全部通过。"""
    recorder = CheckRecorder("test_optimistic_lock")
    created_ids: list[str] = []
    async with open_stack("postgres", acc_dsn) as stack:
        client = stack.client
        try:
            created_ids.append(await _stale_version(recorder, client))
            await _concurrent_writers(recorder, client, created_ids[0])
            await _background_bump(recorder, acc_dsn, client, created_ids[0])
            created_ids.append(await _optional_version(recorder, client))
            await _not_found(recorder, client)
        finally:
            for qa_id in created_ids:
                (await client.delete(f"/api/feedback/golden-qa/{qa_id}")).raise_for_status()
        total = (await client.get("/api/feedback/golden-qa")).json()["total"]
        recorder.equal("恢复现场：删除测试新建的错题后总数回到 5", total, 5)

    error_name = _read_only_enforced(acc_dsn)
    recorder.equal("retrieval_mcp 只读连接池执行 UPDATE 被数据库拒绝（错误类型）", error_name or "未被拒绝", "ReadOnlySqlTransaction")
    first, second = _two_connection_race(acc_dsn)
    recorder.equal("两个连接按同一 version 竞争更新：第一个受影响行数", first, 1)
    recorder.equal("两个连接按同一 version 竞争更新：第二个受影响行数", second, 0)
    with connect(acc_dsn, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("UPDATE golden_qa SET version = 3 WHERE qa_id = %s", (RACE_QA_ID,))
    return recorder.finish({"concurrent_writers": CONCURRENT_WRITERS})


if __name__ == "__main__":
    from _common import acceptance_dsn

    sys.exit(0 if asyncio.run(run(acceptance_dsn())) else 1)
