"""团队共享进化闭环验证：TEAM_MEMORY.md 热读取、SQL_EXAMPLES.yaml Dynamic Few-shot 实时查库与盲区清单流转。"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import json
import logging
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx

from engine.config import ChatMode, LLMAppSettings, LLMProvider, QueryIntent, StorageBackend
from engine.evolution import (
    EvolutionService,
    FileTeamMemoryStore,
    JsonlKnowledgeGapStore,
    YamlSQLExampleStore,
)
from engine.evolution.schemas import SQLExampleCreateRequest
from apps.workbench.main import create_app
from engine.mcp_client.base import BaseMCPClient
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.engine import ChatOrchestrator
from engine.schemas import (
    ChatRequest,
    LLMMessage,
    LLMResponse,
    LLMStreamDelta,
    LLMToolCall,
    LLMUsage,
    MCPToolSpec,
    ProviderRuntimeConfig,
)


class _EvoMCPClient(BaseMCPClient):
    """可编程 Mock MCP 客户端。"""

    def __init__(self, server_name: str, domain: str, tools: list[MCPToolSpec], handlers: dict[str, Any]) -> None:
        self.server_name = server_name
        self.domain = domain
        self._tools = tools
        self._handlers = handlers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def health_check(self) -> bool:
        return True

    async def list_tools(self) -> list[MCPToolSpec]:
        return list(self._tools)

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((tool_name, dict(arguments)))
        handler = self._handlers.get(tool_name)
        if isinstance(handler, Exception):
            raise handler
        return handler(arguments) if callable(handler) else (handler or {})


class _EvoLLMClient:
    """记录每次 generate 与 stream_generate 消息的 Mock LLM 客户端。"""

    def __init__(self, generate_responses: list[LLMResponse], stream_texts: list[str]) -> None:
        self._gen_queue = list(generate_responses)
        self._stream_queue = list(stream_texts)
        self.generate_messages_log: list[list[LLMMessage]] = []

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> LLMResponse:
        self.generate_messages_log.append(list(messages))
        if self._gen_queue:
            return self._gen_queue.pop(0)
        return LLMResponse(text="SUFFICIENT", usage=LLMUsage(prompt_tokens=10, completion_tokens=4, total_tokens=14))

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        text = self._stream_queue.pop(0) if self._stream_queue else ""
        yield LLMStreamDelta(
            text_delta=text,
            ttft_ms=5,
            usage=LLMUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
            done=True,
        )


class _EvoLLMFactory:
    def __init__(self, client: _EvoLLMClient) -> None:
        self._client = client

    def resolve_config(self, cfg: ProviderRuntimeConfig) -> ProviderRuntimeConfig:
        return cfg

    def get_client(self, provider: LLMProvider) -> _EvoLLMClient:
        return self._client


def _doc_tools() -> list[MCPToolSpec]:
    return [
        MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_game_docs"),
        MCPToolSpec(server_name="doc_mcp", domain="doc", name="doc.search_golden_qa"),
    ]


def _db_tools() -> list[MCPToolSpec]:
    return [
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.execute_readonly_sql"),
        MCPToolSpec(server_name="db_mcp", domain="db", name="db.query_table"),
    ]


def _make_settings(tmp_path: Path, **overrides: Any) -> LLMAppSettings:
    return LLMAppSettings(
        STORAGE_BACKEND=StorageBackend.LOCAL,
        TEAM_MEMORY_PATH=tmp_path / "TEAM_MEMORY.md",
        SQL_EXAMPLES_PATH=tmp_path / "SQL_EXAMPLES.yaml",
        KNOWLEDGE_GAPS_PATH=tmp_path / "knowledge_gaps.jsonl",
        BADCASES_PATH=tmp_path / "badcases.jsonl",
        EVAL_EXPERIMENTS_PATH=tmp_path / "eval_experiments.jsonl",
        SANDBOX_JOBS_PATH=tmp_path / "sandbox_jobs.jsonl",
        WORKBENCH_STATE_PATH=tmp_path / "workbench_state.json",
        WORKBENCH_ALLOW_INSECURE_LOCAL_DEV=True,
        RERANK_MIN_SCORE=0.35,
        **overrides,
    )


def test_case1_team_memory_hot_reload_without_restart_and_api_limit_warning(
    tmp_path: Path,
    caplog: Any,
) -> None:
    """用例1：修改 TEAM_MEMORY.md 添加黑话映射后不重启直接提问，QueryPlanner 热读取并打日志；超4000字触发告警。"""
    async def _run() -> None:
        settings = _make_settings(tmp_path, TEAM_MEMORY_WARN_CHARS=4000)
        mem_store = FileTeamMemoryStore(settings.team_memory_path, warn_chars=settings.team_memory_warn_chars)
        sql_store = YamlSQLExampleStore(settings.sql_examples_path)
        gap_store = JsonlKnowledgeGapStore(settings.knowledge_gaps_path)
        evo = EvolutionService(mem_store, sql_store, gap_store, settings)

        doc_client = _EvoMCPClient(
            "doc_mcp",
            "doc",
            _doc_tools(),
            {
                "doc.search_game_docs": {
                    "top1_score": 0.90,
                    "chunks": [
                        {
                            "index": 1,
                            "doc_id": "gift.md",
                            "parent_id": "p1",
                            "heading_path": "超值包",
                            "score": 0.90,
                            "debug_scores": {"rerank": 0.90},
                            "expanded_text": "超级氪金包规则说明。",
                        }
                    ],
                },
                "doc.search_golden_qa": {"hits": []},
            },
        )
        registry = MCPRegistry(clients={"doc_mcp": doc_client})
        await registry.connect_all()

        plan_json = json.dumps(
            {
                "is_topic_shift": False,
                "standalone_query": "超级补给包对应表 sx_cm_offer 怎么配置？",
                "route": "doc_only",
                "doc_queries": ["超级氪金包 配置规则"],
                "db_intent": "",
                "need_clarify": False,
                "clarify_question": "",
            },
            ensure_ascii=False,
        )
        llm = _EvoLLMClient(
            generate_responses=[LLMResponse(text=plan_json), LLMResponse(text="SUFFICIENT")],
            stream_texts=["超级氪金包对应配置规则如下 [1]。"],
        )
        # 在创建 ChatOrchestrator 之后才热修改 TEAM_MEMORY.md（不重启服务）
        orch = ChatOrchestrator(registry, _EvoLLMFactory(llm), settings, evolution_service=evo)  # type: ignore[arg-type]
        settings.team_memory_path.write_text(
            "# 团队共享记忆\n\n## 业务黑话与表映射\n- 超级补给包 -> sx_cm_offer\n",
            encoding="utf-8",
        )

        with caplog.at_level(logging.INFO, logger="engine.orchestration.query_planner"):
            resp = await orch.run(ChatRequest(question="超级氪金包怎么配置？", mode=ChatMode.DEEP))

        assert resp.trace.team_memory_loaded is True
        assert any(
            "query_planner_team_memory_loaded" in rec.message and "超级补给包 -> sx_cm_offer" in rec.message
            for rec in caplog.records
        )
        assert "超级补给包 -> sx_cm_offer" in llm.generate_messages_log[0][-1].content
        await evo.close()

    asyncio.run(_run())

    # 验证 GET / PUT /api/evolution/team-memory 与超 4000 字符告警
    app = create_app(
        settings=_make_settings(tmp_path),
        mcp_registry=MCPRegistry(clients={}),
        llm_factory=_EvoLLMFactory(_EvoLLMClient([], [])),  # type: ignore[arg-type]
        http_client=httpx.AsyncClient(trust_env=False),
    )
    with TestClient(app) as client:
        got = client.get("/api/evolution/team-memory")
        assert got.status_code == 200
        assert "超级补给包 -> sx_cm_offer" in got.json()["content"]

        long_text = "# 团队记忆\n" + ("- 测试条目映射说明\n" * 450)
        put_res = client.put("/api/evolution/team-memory", json={"content": long_text})
        assert put_res.status_code == 200
        body = put_res.json()
        assert body["over_limit"] is True
        assert "4000" in body["warn_message"]


def test_case2_sql_examples_few_shot_recall_and_realtime_db_execution(tmp_path: Path) -> None:
    """用例2：收藏查库范例到 SQL_EXAMPLES.yaml 后相似问法召回 Few-shot（8795 trust_env=False 与离线回退），仍走实时 db_mcp。"""
    async def _run() -> None:
        rerank_requests: list[dict[str, Any]] = []

        def _rerank_handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content.decode("utf-8"))
            rerank_requests.append(payload)
            return httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 0.94}]})

        rerank_client = httpx.AsyncClient(
            transport=httpx.MockTransport(_rerank_handler),
            trust_env=False,
        )
        settings = _make_settings(tmp_path, SQL_EXAMPLE_MIN_SCORE=0.20)
        mem_store = FileTeamMemoryStore(settings.team_memory_path)
        sql_store = YamlSQLExampleStore(
            settings.sql_examples_path,
            rerank_url="http://127.0.0.1:8795/v1/rerank",
            http_client=rerank_client,
        )
        # 校验非只读 SQL 会被拒绝
        try:
            sql_store.add_example(
                SQLExampleCreateRequest(question="危险测试", tables=["sx_cm_offer"], sql="DELETE FROM sx_cm_offer")
            )
            raise AssertionError("Non-readonly SQL must be rejected")
        except Exception as exc:
            assert "只读" in str(exc)

        saved = sql_store.add_example(
            SQLExampleCreateRequest(
                question="每日特惠礼包限购次数和刷新CD是多少？",
                tables=["sx_cm_offer"],
                sql="SELECT pack_name, buy_limit, refresh_cd FROM sx_cm_offer WHERE pack_name LIKE '%每日特惠%' LIMIT 20",
                note="refresh_cd 单位为秒，需除以 86400 换算天",
            )
        )
        assert settings.sql_examples_path.exists()
        assert sql_store._http._trust_env is False

        gap_store = JsonlKnowledgeGapStore(settings.knowledge_gaps_path)
        evo = EvolutionService(mem_store, sql_store, gap_store, settings)
        db_client = _EvoMCPClient(
            "db_mcp",
            "db",
            _db_tools(),
            {
                "db.execute_readonly_sql": {
                    "schema_name": "game_db",
                    "table_name": "sx_cm_offer",
                    "row_count": 1,
                    "columns": ["pack_name", "buy_limit", "refresh_cd"],
                    "rows": [{"pack_name": "每日特惠", "buy_limit": 2, "refresh_cd": 86400}],
                }
            },
        )
        registry = MCPRegistry(clients={"db_mcp": db_client})
        await registry.connect_all()

        plan_json = json.dumps(
            {
                "is_topic_shift": False,
                "standalone_query": "每日特惠礼包的刷新周期与限购上限是多少？",
                "route": "db_only",
                "doc_queries": [],
                "db_intent": "查询 sx_cm_offer 每日特惠实时配置",
                "need_clarify": False,
                "clarify_question": "",
            },
            ensure_ascii=False,
        )
        llm = _EvoLLMClient(
            generate_responses=[
                LLMResponse(text=plan_json),
                LLMResponse(
                    tool_calls=[
                        LLMToolCall(
                            id="sql1",
                            name="db__execute_readonly_sql",
                            arguments={"sql": saved.sql},
                        )
                    ]
                ),
                LLMResponse(text="DB_READY"),
            ],
            stream_texts=["每日特惠礼包当前实时配置为限购 2 次、刷新 CD 86400 秒（1天）[DB1]。"],
        )
        orch = ChatOrchestrator(registry, _EvoLLMFactory(llm), settings, evolution_service=evo)  # type: ignore[arg-type]
        resp = await orch.run(ChatRequest(question="每日特惠现在一天能买几次、多久刷一次？", mode=ChatMode.DEEP))

        assert resp.trace.intent == QueryIntent.DB_ONLY
        assert len(rerank_requests) == 1
        assert len(resp.trace.recalled_sql_examples) == 1
        assert resp.trace.recalled_sql_examples[0].id == saved.id
        assert resp.trace.recalled_sql_examples[0].retriever_mode == "rerank"
        assert "Dynamic Few-shot" in llm.generate_messages_log[1][-1].content
        assert saved.sql in llm.generate_messages_log[1][-1].content
        assert len(db_client.calls) == 1
        assert db_client.calls[0][0] == "db.execute_readonly_sql"
        assert resp.trace.db_evidence[0].rows[0]["buy_limit"] == 2

        # 离线词汇回退验证（8795 未启动时自动降级为 lexical_fallback 仍可召回）
        offline_store = YamlSQLExampleStore(
            settings.sql_examples_path,
            rerank_url="http://127.0.0.1:8795/v1/rerank",
            http_client=httpx.AsyncClient(
                transport=httpx.MockTransport(lambda _r: httpx.Response(503, json={"error": "offline"})),
                trust_env=False,
            ),
        )
        assert offline_store._http._trust_env is False
        fallback_hits = await offline_store.retrieve("每日特惠礼包刷新CD和限购次数", top_k=3, min_score=0.20)
        assert len(fallback_hits) == 1
        assert fallback_hits[0].retriever_mode == "lexical_fallback"
        await offline_store.close()
        await rerank_client.aclose()

    asyncio.run(_run())


def test_case3_thumbs_down_and_auto_gaps_lifecycle_and_append_memory(tmp_path: Path) -> None:
    """用例3：点 👎 记录到盲区清单并支持标记已解决；自动采集低分/数值告警/查库失败盲区；支持一键补充记忆。"""
    settings = _make_settings(tmp_path)
    app = create_app(
        settings=settings,
        mcp_registry=MCPRegistry(clients={}),
        llm_factory=_EvoLLMFactory(_EvoLLMClient([], [])),  # type: ignore[arg-type]
        http_client=httpx.AsyncClient(trust_env=False),
    )
    with TestClient(app) as client:
        fb_res = client.post(
            "/api/evolution/feedback",
            json={
                "vote": "down",
                "question": "星舰改名卡在哪里买？",
                "answer": "暂未找到相关说明",
                "reason": "策划文档缺少商城道具映射",
                "request_id": "req_gap_1",
                "mode": "deep",
                "intent": "doc_only",
                "top1_score": 0.21,
            },
        )
        assert fb_res.status_code == 200
        gap_id = fb_res.json()["gap_id"]
        assert gap_id

        open_list = client.get("/api/evolution/gaps?status=open")
        assert open_list.status_code == 200
        assert open_list.json()["open_count"] == 1
        assert open_list.json()["items"][0]["gap_id"] == gap_id

        resolved = client.patch(
            f"/api/evolution/gaps/{gap_id}/resolve",
            json={"resolved_note": "已补录道具表映射"},
        )
        assert resolved.status_code == 200
        assert resolved.json()["status"] == "resolved"

        after_open = client.get("/api/evolution/gaps?status=open")
        assert after_open.json()["open_count"] == 0

        # 一键追加到 TEAM_MEMORY.md 并自动解决对应盲区
        fb2 = client.post(
            "/api/evolution/feedback",
            json={"vote": "down", "question": "黑话：大月卡叫啥表？", "reason": "表名缺失", "request_id": "req_gap_2"},
        )
        gap2_id = fb2.json()["gap_id"]
        appended = client.post(
            "/api/evolution/team-memory/append",
            json={"section": "业务黑话与表映射", "entry": "周期特权 -> sx_cm_sub", "resolve_gap_id": gap2_id},
        )
        assert appended.status_code == 200
        assert "周期特权 -> sx_cm_sub" in appended.json()["content"]
        assert client.get("/api/evolution/gaps?status=open").json()["open_count"] == 0
        assert client.app.state.evolution_service.sql_example_store._http._trust_env is False

    # 自动采集校验：检索低分拒答自动记录 low_retrieval_score
    async def _run_auto_gap() -> None:
        evo = EvolutionService(
            FileTeamMemoryStore(settings.team_memory_path),
            YamlSQLExampleStore(settings.sql_examples_path),
            JsonlKnowledgeGapStore(settings.knowledge_gaps_path),
            settings,
        )
        low_doc = _EvoMCPClient(
            "doc_mcp",
            "doc",
            _doc_tools(),
            {
                "doc.search_game_docs": {"top1_score": 0.12, "chunks": []},
                "doc.search_golden_qa": {"hits": []},
            },
        )
        registry = MCPRegistry(clients={"doc_mcp": low_doc})
        await registry.connect_all()
        orch = ChatOrchestrator(registry, _EvoLLMFactory(_EvoLLMClient([], [])), settings, evolution_service=evo)  # type: ignore[arg-type]
        await orch.run(ChatRequest(question="不存在的绝密系统怎么玩？", mode=ChatMode.FAST), request_id="req_low_1")
        gaps = evo.list_gaps(status="open")
        assert any(g.trigger == "low_retrieval_score" and g.request_id == "req_low_1" for g in gaps.items)
        await evo.close()

    asyncio.run(_run_auto_gap())
