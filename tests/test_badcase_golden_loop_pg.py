"""PG 模式（STORAGE_BACKEND=postgres）错题回流闭环端到端集成测试。

完整验证 4 个核心环节：
1. 触发 Badcase：针对存在知识盲区/口径偏差的问题提交反馈，写入 PG `badcases` 表；
2. 审核转正：补充标准答案并审核入库，写入 PG `golden_qa`（`is_stale=FALSE`）与 `golden_qa_doc_links`；
3. 检索生效：重新检索原问题及近义问法，确认 `retrieval_mcp` 从 PG 召回 `golden_qa` 并修正回答；
4. 过期失效：模拟源文档变更将该条 `golden_qa` 标记为 `is_stale=TRUE`，再次检索确认不再召回。
"""
from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
import hashlib
import logging
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import numpy as np
import psycopg
import pytest

from engine.config import LLMAppSettings, LLMProvider, RefusalStage
from engine.llm.base import BaseLLMClient
from engine.llm.factory import LLMClientFactory
from apps.workbench.main import create_app
from engine.mcp_client.base import BaseMCPClient
from engine.mcp_client.registry import MCPRegistry
from engine.schemas import (
    LLMMessage,
    LLMResponse,
    LLMStreamDelta,
    LLMUsage,
    MCPToolSpec,
    ProviderRuntimeConfig,
)
from engine.retrieval.retrieval_mcp.admin_api import create_admin_router
from engine.retrieval.retrieval_mcp.config import RetrievalMCPSettings
from engine.retrieval.retrieval_mcp.pg_golden_qa_store import PostgresGoldenQAStore
from engine.retrieval.retrieval_mcp.pg_parent_store import PostgresParentStore
from engine.retrieval.retrieval_mcp.pg_pool import ReadOnlyPGPool
from engine.retrieval.retrieval_mcp.pg_retrieval_config_store import PostgresRetrievalConfigStore

logger = logging.getLogger("test_badcase_golden_loop_pg")

BASE_DIR = Path(__file__).resolve().parents[1]
SQL_INIT_PATH = BASE_DIR / "sql" / "001_init_pg.sql"
TEST_DB_NAME = "doc_rag_acceptance"
ADMIN_TOKEN = "loop-test-token"
MCP_ADMIN_BASE_URL = "http://retrieval-mcp.test"

TEST_DOC_ID = "SF_A04_周期特权.md"
TEST_DOC_HASH_V1 = hashlib.sha256(b"monthly-card-v1-outdated").hexdigest()
TEST_DOC_HASH_V2 = hashlib.sha256(b"monthly-card-v2-updated").hexdigest()

ORIG_QUESTION = "基础月卡最多能累计多少天？"
SYNONYM_QUESTION = "基础月卡累计天数上限是多少？"
VERIFIED_ANSWER = "基础月卡最多可累计 180 天，达到上限后无法继续购买续期。"


def _mask_dsn(dsn: str) -> str:
    parts = urlsplit(dsn)
    netloc = parts.netloc
    if "@" in netloc:
        userinfo, host = netloc.rsplit("@", 1)
        user = userinfo.split(":", 1)[0]
        netloc = f"{user}:***@{host}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _replace_db_name(dsn: str, db_name: str) -> str:
    parts = urlsplit(dsn)
    return urlunsplit((parts.scheme, parts.netloc, f"/{db_name}", parts.query, parts.fragment))


def _load_test_dsn() -> str:
    load_dotenv(BASE_DIR / ".env", override=False, encoding="utf-8")
    raw_dsn = os.environ.get("DATABASE_URL", "").strip()
    if not raw_dsn:
        pytest.skip("未配置 DATABASE_URL，跳过 PostgreSQL 闭环集成测试")
    return _replace_db_name(raw_dsn, TEST_DB_NAME)


def _prepare_test_database(test_dsn: str) -> None:
    """确保隔离测试库存在、Schema 就绪，并写入一条测试文档指纹。"""
    admin_dsn = _replace_db_name(test_dsn, "postgres")
    try:
        with psycopg.connect(admin_dsn, connect_timeout=5, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB_NAME,))
                if cur.fetchone() is None:
                    cur.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    except Exception as exc:
        pytest.skip(f"无法连接 PostgreSQL ({_mask_dsn(admin_dsn)}): {exc}")

    ddl = SQL_INIT_PATH.read_text(encoding="utf-8")
    with psycopg.connect(test_dsn, connect_timeout=5, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(ddl)
            cur.execute(
                "TRUNCATE TABLE golden_qa_doc_links, golden_qa, badcases, eval_reports, retrieval_configs"
            )
            cur.execute("DELETE FROM parent_chunks WHERE doc_id = %s", (TEST_DOC_ID,))
            cur.execute("DELETE FROM documents WHERE doc_id = %s", (TEST_DOC_ID,))
            cur.execute(
                """
                INSERT INTO documents (doc_id, rel_path, doc_hash, status, version, system_module)
                VALUES (%s, %s, %s, 'active', '1.0', 'vip')
                """,
                (TEST_DOC_ID, TEST_DOC_ID, TEST_DOC_HASH_V1),
            )
            cur.execute(
                """
                INSERT INTO parent_chunks (
                    parent_id, doc_id, level, heading_path, content, char_len, content_hash, extra_meta
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                """,
                (
                    f"{TEST_DOC_ID}#DOC",
                    TEST_DOC_ID,
                    0,
                    "周期特权系统",
                    "基础月卡售价30元，每日发放90钻石（累计规则待补充）。",
                    32,
                    TEST_DOC_HASH_V1,
                    "{}",
                ),
            )


class _SemanticKeywordEmbedder:
    """确定性轻量语义向量器：使原问法与近义问法在余弦空间高相似度命中。"""

    _DIM = 8
    _KEYWORDS = ("基础", "月卡", "累计", "天数", "上限", "多少", "购买", "续期")

    def encode(self, texts: list[str], **_kwargs: Any) -> np.ndarray:
        rows: list[list[float]] = []
        for text in texts:
            vec = [1.0 if kw in text else 0.05 for kw in self._KEYWORDS]
            norm = float(np.linalg.norm(vec))
            rows.append([v / norm for v in vec])
        return np.asarray(rows, dtype=np.float32)


class _InProcessRetrievalMCPClient(BaseMCPClient):
    """进程内 MCP 桥接：doc.search_golden_qa 直连 PG 只读 Store，doc.search_game_docs 模拟低置信度盲区。"""

    def __init__(self, qa_store: PostgresGoldenQAStore) -> None:
        self.server_name = "doc_mcp"
        self.domain = "doc"
        self._qa_store = qa_store

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def health_check(self) -> bool:
        return True

    async def list_tools(self) -> list[MCPToolSpec]:
        return [
            MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_game_docs"),
            MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_golden_qa"),
        ]

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "doc.search_golden_qa":
            resp = self._qa_store.search(
                query=str(arguments.get("query", "")),
                top_k=int(arguments.get("top_k", 3)),
                min_score=float(arguments.get("min_score", 0.85)),
            )
            return resp.model_dump(mode="json")
        if tool_name == "doc.search_game_docs":
            # 模拟文档中缺少“累计上限天数”明细，Top1 置信度低于拒答阈值 0.30
            return {
                "query": arguments.get("query", ""),
                "expand_mode": "none",
                "top1_score": 0.18,
                "refusal_recommended": True,
                "chunks": [
                    {
                        "index": 1,
                        "doc_id": TEST_DOC_ID,
                        "doc_hash": TEST_DOC_HASH_V1,
                        "heading_path": "周期特权系统 > 基础月卡",
                        "score": 0.18,
                        "expanded_text": "基础月卡售价30元，每日发放90钻石。",
                    }
                ],
            }
        raise ValueError(f"Unsupported tool: {tool_name}")


class _ContextAwareMockLLM(BaseLLMClient):
    """根据注入的 golden_hits 上下文生成回答，验证检索修正效果。"""

    provider = LLMProvider.DEEPSEEK

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> LLMResponse:
        return LLMResponse(text="ok", usage=LLMUsage(prompt_tokens=10, completion_tokens=2, total_tokens=12))

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        prompt_text = "\n".join(m.content for m in messages)
        if VERIFIED_ANSWER in prompt_text:
            answer = f"根据已核实的黄金错题库：{VERIFIED_ANSWER}"
        else:
            answer = "文档中未明确说明基础月卡的累计天数上限。"
        yield LLMStreamDelta(text_delta=answer, ttft_ms=5)
        yield LLMStreamDelta(
            usage=LLMUsage(prompt_tokens=20, completion_tokens=15, total_tokens=35),
            done=True,
            ttft_ms=5,
            total_ms=10,
        )


def _fetch_db_snapshot(test_dsn: str, stage: str) -> dict[str, Any]:
    """查询 PG 中 badcases / golden_qa / golden_qa_doc_links / documents 状态快照并打印日志。"""
    with psycopg.connect(test_dsn, connect_timeout=5) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT badcase_id, status, reason_tag, graduated_golden_qa_id FROM badcases ORDER BY created_at"
        )
        badcases = [
            {"badcase_id": r[0], "status": r[1], "reason_tag": r[2], "graduated_golden_qa_id": r[3]}
            for r in cur.fetchall()
        ]
        cur.execute(
            "SELECT qa_id, question, is_stale, status, stale_reason, source_badcase_id, version "
            "FROM golden_qa ORDER BY created_at"
        )
        golden_qa = [
            {
                "qa_id": r[0],
                "question": r[1],
                "is_stale": r[2],
                "status": r[3],
                "stale_reason": r[4],
                "source_badcase_id": r[5],
                "version": r[6],
            }
            for r in cur.fetchall()
        ]
        cur.execute("SELECT qa_id, doc_id, bound_doc_hash FROM golden_qa_doc_links ORDER BY qa_id, doc_id")
        links = [{"qa_id": r[0], "doc_id": r[1], "bound_doc_hash": r[2][:12]} for r in cur.fetchall()]
        cur.execute("SELECT doc_id, doc_hash FROM documents WHERE doc_id = %s", (TEST_DOC_ID,))
        docs = [{"doc_id": r[0], "doc_hash": r[1][:12]} for r in cur.fetchall()]

    snapshot = {"stage": stage, "badcases": badcases, "golden_qa": golden_qa, "links": links, "docs": docs}
    logger.info("[DB SNAPSHOT][%s] %s", stage, snapshot)
    return snapshot


@contextmanager
def _build_pg_loop_clients(
    test_dsn: str,
) -> Iterator[tuple[TestClient, PostgresParentStore, PostgresGoldenQAStore]]:
    """装配 STORAGE_BACKEND=postgres 模式的 retrieval_mcp 与 llm_app 测试客户端。"""
    mcp_cfg = RetrievalMCPSettings(
        STORAGE_BACKEND="postgres",
        DATABASE_URL=test_dsn,
        RETRIEVAL_MCP_ADMIN_TOKEN=ADMIN_TOKEN,
    )
    ro_pool = ReadOnlyPGPool(dsn=test_dsn, min_size=1, max_size=4, connect_timeout=5)
    parent_store = PostgresParentStore(pg_pool=ro_pool)
    config_store = PostgresRetrievalConfigStore(
        pg_pool=ro_pool, default_refusal_threshold=mcp_cfg.refusal_top1_threshold
    )
    qa_store = PostgresGoldenQAStore(
        pg_pool=ro_pool, parent_store=parent_store, embed_model=_SemanticKeywordEmbedder()
    )
    mcp_admin_app = FastAPI(title="retrieval_mcp-loop-test")
    mcp_admin_app.include_router(create_admin_router(parent_store, qa_store, mcp_cfg, config_store))

    admin_http = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mcp_admin_app), base_url=MCP_ADMIN_BASE_URL, timeout=10.0
    )
    llm_settings = LLMAppSettings(
        STORAGE_BACKEND="postgres",
        DATABASE_URL=test_dsn,
        RETRIEVAL_MCP_ADMIN_URL=MCP_ADMIN_BASE_URL,
        RETRIEVAL_MCP_ADMIN_TOKEN=ADMIN_TOKEN,
        GOLDEN_QA_MIN_SCORE=0.80,
        WORKBENCH_ALLOW_INSECURE_LOCAL_DEV=True,
    )
    llm_factory = LLMClientFactory(
        settings=llm_settings, clients={LLMProvider.DEEPSEEK: _ContextAwareMockLLM()}
    )
    mcp_registry = MCPRegistry(clients={"doc_mcp": _InProcessRetrievalMCPClient(qa_store)})
    app = create_app(
        settings=llm_settings,
        mcp_registry=mcp_registry,
        llm_factory=llm_factory,
        http_client=admin_http,
    )
    try:
        with TestClient(app) as client:
            yield client, parent_store, qa_store
    finally:
        ro_pool.close()


def test_badcase_to_golden_qa_closed_loop_postgres(caplog: pytest.LogCaptureFixture) -> None:
    """验证 STORAGE_BACKEND=postgres 下 Badcase -> 审核转正 -> 检索生效 -> 过期失效 全链路。"""
    caplog.set_level(logging.INFO, logger="test_badcase_golden_loop_pg")
    test_dsn = _load_test_dsn()
    _prepare_test_database(test_dsn)

    with _build_pg_loop_clients(test_dsn) as (client, parent_store, _qa_store):
        # 0. 基线提问：存在知识盲区，未命中 golden_qa，触发检索层拒答
        base_resp = client.post("/api/chat", json={"question": ORIG_QUESTION, "mode": "fast"})
        assert base_resp.status_code == 200
        base_data = base_resp.json()
        assert base_data["trace"]["refusal_stage"] == RefusalStage.RETRIEVAL.value
        assert base_data["trace"]["golden_hits"] == []
        logger.info(
            "[RETRIEVAL][0_baseline] query=%r golden_hits=%d refusal_stage=%s",
            ORIG_QUESTION,
            len(base_data["trace"]["golden_hits"]),
            base_data["trace"]["refusal_stage"],
        )

        # 1. 触发 Badcase：提交反馈写入 PG badcases 表
        bc_resp = client.post(
            "/api/feedback/badcases",
            json={
                "reason": "retrieval_miss",
                "note": "月卡累计上限180天在文档中未写明",
                "answer": base_data["answer"],
                "trace": base_data["trace"],
            },
        )
        assert bc_resp.status_code == 200
        badcase_id = bc_resp.json()["badcase_id"]
        snap1 = _fetch_db_snapshot(test_dsn, "1_after_badcase_created")
        assert len(snap1["badcases"]) == 1
        assert snap1["badcases"][0]["status"] == "pending"
        assert snap1["golden_qa"] == []

        # 2. 审核转正：补充标准答案入库 PG golden_qa 表（is_stale=FALSE）
        grad_resp = client.post(
            f"/api/feedback/badcases/{badcase_id}/graduate-golden",
            json={
                "question": ORIG_QUESTION,
                "verified_answer": VERIFIED_ANSWER,
                "reasoning_note": "运营口径确认：基础月卡最多累计180天。",
                "bound_docs": [{"doc_id": TEST_DOC_ID, "doc_hash": TEST_DOC_HASH_V1}],
            },
        )
        assert grad_resp.status_code == 200
        qa_id = grad_resp.json()["graduated_golden_qa_id"]
        assert qa_id.startswith("gqa_")

        snap2 = _fetch_db_snapshot(test_dsn, "2_after_graduate_golden")
        assert snap2["badcases"][0]["status"] == "graduated_golden_qa"
        assert snap2["badcases"][0]["graduated_golden_qa_id"] == qa_id
        assert len(snap2["golden_qa"]) == 1
        assert snap2["golden_qa"][0]["is_stale"] is False
        assert snap2["golden_qa"][0]["status"] == "active"
        assert snap2["links"][0]["doc_id"] == TEST_DOC_ID

        # 3. 检索生效：原问法 + 近义问法均从 PG 成功召回 golden_qa 并修正回答
        for label, query_text in (("exact", ORIG_QUESTION), ("synonym", SYNONYM_QUESTION)):
            hit_resp = client.post("/api/chat", json={"question": query_text, "mode": "fast"})
            assert hit_resp.status_code == 200
            hit_data = hit_resp.json()
            golden_hits = hit_data["trace"]["golden_hits"]
            assert len(golden_hits) == 1
            assert golden_hits[0]["qa_id"] == qa_id
            assert golden_hits[0]["similarity"] >= 0.80
            assert hit_data["trace"]["refusal_stage"] == RefusalStage.NONE.value
            assert "180 天" in hit_data["answer"]
            logger.info(
                "[RETRIEVAL][3_active_%s] query=%r hit_qa_id=%s similarity=%.4f answer=%r",
                label,
                query_text,
                golden_hits[0]["qa_id"],
                golden_hits[0]["similarity"],
                hit_data["answer"],
            )

        # 4. 过期失效：模拟源文档变更并标记 golden_qa.is_stale=TRUE，确认不再召回
        with psycopg.connect(test_dsn, connect_timeout=5, autocommit=True) as conn, conn.cursor() as cur:
            cur.execute(
                "UPDATE documents SET doc_hash = %s WHERE doc_id = %s",
                (TEST_DOC_HASH_V2, TEST_DOC_ID),
            )
            cur.execute(
                "UPDATE parent_chunks SET content_hash = %s WHERE doc_id = %s",
                (TEST_DOC_HASH_V2, TEST_DOC_ID),
            )
        parent_store.reload()

        stale_resp = client.patch(
            f"/api/feedback/golden-qa/{qa_id}",
            json={"status": "stale", "refresh_doc_hashes": False, "expected_version": 1},
        )
        assert stale_resp.status_code == 200
        assert stale_resp.json()["is_stale"] is True

        snap4 = _fetch_db_snapshot(test_dsn, "4_after_marked_stale")
        assert snap4["golden_qa"][0]["is_stale"] is True
        assert snap4["golden_qa"][0]["status"] == "stale"
        assert snap4["golden_qa"][0]["version"] == 2

        for label, query_text in (("exact", ORIG_QUESTION), ("synonym", SYNONYM_QUESTION)):
            stale_chat = client.post("/api/chat", json={"question": query_text, "mode": "fast"})
            assert stale_chat.status_code == 200
            stale_data = stale_chat.json()
            assert stale_data["trace"]["golden_hits"] == []
            assert stale_data["trace"]["refusal_stage"] == RefusalStage.RETRIEVAL.value
            assert "180 天" not in stale_data["answer"]
            logger.info(
                "[RETRIEVAL][4_stale_%s] query=%r golden_hits=%d refusal_stage=%s",
                label,
                query_text,
                len(stale_data["trace"]["golden_hits"]),
                stale_data["trace"]["refusal_stage"],
            )
