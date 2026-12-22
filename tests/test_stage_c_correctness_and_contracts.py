"""阶段 C 回归测试：纯文档握手、Pack 路由对齐、单位换算与防误报、DB 离线 Prompt 透传、Golden QA 作用域守卫、db_mcp ToolError 契约。"""
from __future__ import annotations

from collections.abc import AsyncIterator
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from apps.workbench.startup_checks import verify_downstream_project_handshakes
from engine.config import ChatMode, LLMAppSettings, LLMProvider, QueryIntent
from engine.conflict_checker import (
    are_quantities_equivalent,
    detect_doc_db_conflicts,
    infer_column_unit,
)
from engine.db_mcp.config import DBMCPSettings
from engine.db_mcp.exceptions import SQLGuardViolationError, TableNotFoundError
from engine.db_mcp.server import ToolError, _invoke_db_tool, create_app
from engine.db_mcp.tests.conftest import MockMySQLAdapter
from engine.eval import constants as eval_constants
from engine.llm.base import BaseLLMClient
from engine.llm.factory import LLMClientFactory
from engine.mcp_client.base import BaseMCPClient
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.citations import detect_generation_refusal, validate_and_extract_citations
from engine.orchestration.engine import ChatOrchestrator
from engine.orchestration.intent_router import HybridIntentRouter
from engine.orchestration.query_planner import QueryPlanner
from engine.orchestration import refusal_phrases
from engine.pack_loader import ProjectHandshakeMismatchError, load_project_context
from engine.schemas import (
    ChatRequest,
    DBEvidenceItem,
    LLMMessage,
    LLMResponse,
    LLMStreamDelta,
    LLMUsage,
    MCPServerConfig,
    MCPToolSpec,
    ProviderRuntimeConfig,
    RetrievedChunkRef,
)
from fastapi.testclient import TestClient

BASE_DIR = Path(__file__).resolve().parents[1]


class _FakeHTTPClientStub(BaseMCPClient):
    def __init__(self, server_name: str, domain: str, url: str) -> None:
        self.server_name = server_name
        self.domain = domain
        self.config = MCPServerConfig(name=server_name, domain=domain, url=url)

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def health_check(self) -> bool:
        return True

    async def list_tools(self) -> list[MCPToolSpec]:
        return []

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return {}


class _CaptureLLMClient(BaseLLMClient):
    def __init__(self, generate_responses: list[LLMResponse] | None = None, stream_text: str = "回答 [1]。") -> None:
        self.provider = LLMProvider.DEEPSEEK
        self._gen = list(generate_responses or [])
        self._stream_text = stream_text
        self.captured_stream_messages: list[list[LLMMessage]] = []
        self.stream_calls = 0

    async def generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> LLMResponse:
        if self._gen:
            return self._gen.pop(0)
        return LLMResponse(text="SUFFICIENT")

    async def stream_generate(
        self,
        messages: list[LLMMessage],
        config: ProviderRuntimeConfig,
        tools: list[MCPToolSpec] | None = None,
    ) -> AsyncIterator[LLMStreamDelta]:
        self.stream_calls += 1
        self.captured_stream_messages.append(list(messages))
        yield LLMStreamDelta(text_delta=self._stream_text, ttft_ms=5)
        yield LLMStreamDelta(usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15), done=True)


class _SimpleMCPClient(BaseMCPClient):
    def __init__(self, server_name: str, domain: str, handlers: dict[str, Any]) -> None:
        self.server_name = server_name
        self.domain = domain
        self._handlers = handlers

    async def connect(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def health_check(self) -> bool:
        return True

    async def list_tools(self) -> list[MCPToolSpec]:
        return [
            MCPToolSpec(server_name=self.server_name, domain=self.domain, name=name)
            for name in self._handlers
        ]

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        h = self._handlers[tool_name]
        return h(arguments) if callable(h) else h


# 1. 纯文档模式（db_enabled: false）握手跳过 db_mcp，且 db_enabled: true 校验 mismatch 拒启
@pytest.mark.asyncio
async def test_startup_handshake_skips_db_in_pure_doc_mode_and_checks_db_when_enabled() -> None:
    requested_urls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        if request.url.port == 8790:
            return httpx.Response(200, json={"status": "ok", "project_id": "demo_doc_only"})
        return httpx.Response(500, json={"error": "should_not_be_called"})

    doc_only_ctx = load_project_context("demo_doc_only", base_dir=BASE_DIR)
    settings = LLMAppSettings(
        PROJECT_PACK="demo_doc_only",
        project_context=doc_only_ctx,
        RETRIEVAL_MCP_URL="http://127.0.0.1:8790",
    )
    registry = MCPRegistry(
        clients={
            "doc_mcp": _FakeHTTPClientStub("doc_mcp", "doc", "http://127.0.0.1:8790/mcp"),
            "db_mcp": _FakeHTTPClientStub("db_mcp", "db", "http://127.0.0.1:8791/mcp"),
        }
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
        await verify_downstream_project_handshakes(settings, client, registry)
    assert requested_urls == ["http://127.0.0.1:8790/health"]

    # When db_enabled=True and db_mcp returns wrong project_id -> must reject startup
    starfield_ctx = load_project_context("demo_starfield", base_dir=BASE_DIR)
    sf_settings = LLMAppSettings(
        PROJECT_PACK="demo_starfield",
        project_context=starfield_ctx,
        RETRIEVAL_MCP_URL="http://127.0.0.1:8790",
    )

    def _mismatch_handler(request: httpx.Request) -> httpx.Response:
        if request.url.port == 8790:
            return httpx.Response(200, json={"status": "ok", "project_id": "demo_starfield"})
        return httpx.Response(200, json={"status": "ok", "project_id": "other_game"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(_mismatch_handler)) as client:
        with pytest.raises(ProjectHandshakeMismatchError, match="other_game"):
            await verify_downstream_project_handshakes(sf_settings, client, registry)


# 2. Pack 驱动路由对齐（sx_* 表、cfg_k、无前缀表清单、纯文档包）
@pytest.mark.asyncio
async def test_pack_driven_routing_alignment_starfield_and_doc_only() -> None:
    sf_ctx = load_project_context("demo_starfield", base_dir=BASE_DIR)
    fast_router = HybridIntentRouter(llm_factory=None, llm_fallback_enabled=False, project_context=sf_ctx)
    deep_planner = QueryPlanner(llm_factory=None, project_context=sf_ctx)

    for q in ("查询 sx_mall_offer 表当前配置", "帮我查 cfg_k=1001 的售价"):
        d_fast, _ = await fast_router.route(q, db_available=True)
        p_deep, _ = await deep_planner.plan(q, history=[], db_available=True)
        assert d_fast.intent == QueryIntent.DB_ONLY
        assert p_deep.route == QueryIntent.DB_ONLY
        assert p_deep.planner_layer == "L1_rule"

    # 纯文档包（db_enabled: false）：即使用户提“数据库”，也不报 db_mcp 降级告警，固定 doc_only
    doc_ctx = load_project_context("demo_doc_only", base_dir=BASE_DIR)
    doc_router = HybridIntentRouter(llm_factory=None, llm_fallback_enabled=False, project_context=doc_ctx)
    doc_planner = QueryPlanner(llm_factory=None, project_context=doc_ctx)
    d_doc, _ = await doc_router.route("查一下数据库表清单", db_available=True)
    p_doc, _ = await doc_planner.plan("查一下数据库表清单", history=[], db_available=True)
    assert d_doc.intent == QueryIntent.DOC_ONLY
    assert d_doc.degraded_from is None
    assert p_doc.route == QueryIntent.DOC_ONLY
    assert p_doc.degraded_from is None


# 3. 经典单位与列推断 Bug 回归 + demo_starfield 字段（fen_n, rf_s, crit_bp, gain_pm, on_b）
def test_unit_normalizer_and_conflict_checker_regressions() -> None:
    sf_ctx = load_project_context("demo_starfield", base_dir=BASE_DIR)

    # 3a) admin_price / min_level 绝不误判为分钟
    assert infer_column_unit("admin_price", default_unit="元") == "元"
    assert infer_column_unit("min_level", default_unit="") == ""
    assert infer_column_unit("cd_min") == "分钟"
    assert infer_column_unit("rf_s") == "秒"
    assert infer_column_unit("fen_n") == "分"
    assert infer_column_unit("crit_bp") == "万分比"
    assert infer_column_unit("gain_pm") == "千分比"

    # 3b) 1 小时 vs 1 秒 必须判冲突（绝不因为数字都是 1 而跳过单位校验）
    assert are_quantities_equivalent(1, "小时", 1, "秒", project_context=sf_ctx) is False
    assert are_quantities_equivalent(1, "小时", 3600, "秒", project_context=sf_ctx) is True
    assert are_quantities_equivalent(17, "元", 1700, "分", project_context=sf_ctx) is True
    assert are_quantities_equivalent(15, "%", 1500, "万分比", project_context=sf_ctx) is True
    assert are_quantities_equivalent(1.27, "倍", 1270, "千分比", project_context=sf_ctx) is True

    # 3c) 完整冲突检测：等价单位不误报，真实冲突必报
    chunk_eq = RetrievedChunkRef(
        index=1,
        doc_id="shop.md",
        score=0.9,
        expanded_text="星域补给包售价17元，刷新间隔1小时，暴击率15%，增益1.27倍，默认开启。",
    )
    db_eq = DBEvidenceItem(
        index=1,
        tool_name="db.query_table",
        table_name="sx_mall_offer",
        rows=[{"cfg_k": 1001, "fen_n": 1700, "rf_s": 3600, "crit_bp": 1500, "gain_pm": 1270, "on_b": 1}],
        row_count=1,
    )
    assert detect_doc_db_conflicts([chunk_eq], [db_eq], project_context=sf_ctx) == []

    # 1 小时 vs 1 秒、on_b=0 vs 默认开启、crit_bp=2000 vs 15% 全部检出冲突
    db_diff = DBEvidenceItem(
        index=1,
        tool_name="db.query_table",
        table_name="sx_mall_offer",
        rows=[{"cfg_k": 1001, "fen_n": 1700, "rf_s": 1, "crit_bp": 2000, "gain_pm": 1270, "on_b": 0}],
        row_count=1,
    )
    conflicts = detect_doc_db_conflicts([chunk_eq], [db_diff], project_context=sf_ctx)
    labels = {c.label for c in conflicts}
    assert "刷新间隔" in labels
    assert "开关状态" in labels
    assert "概率/倍率" in labels
    assert "价格" not in labels

    # 3d) 多行实体对齐：文档描述 cfg_k=1002 售价30元，不应误与第0行 cfg_k=1001 (600分) 判冲突
    chunk_row2 = RetrievedChunkRef(
        index=1,
        doc_id="shop.md",
        heading_path="cfg_k=1002 豪华包",
        score=0.9,
        expanded_text="豪华包（cfg_k=1002）售价30元。",
    )
    db_multi = DBEvidenceItem(
        index=1,
        tool_name="db.query_table",
        table_name="sx_mall_offer",
        rows=[
            {"cfg_k": 1001, "name": "新手包", "fen_n": 600},
            {"cfg_k": 1002, "name": "豪华包", "fen_n": 3000},
        ],
        row_count=2,
    )
    assert detect_doc_db_conflicts([chunk_row2], [db_multi], project_context=sf_ctx) == []

    # 3e) V1.0 历史留档文档不误判为 V1.2 现行冲突
    chunk_v10 = RetrievedChunkRef(
        index=1,
        doc_id="changelog_v1.0.md",
        heading_path="V1.0 历史存档",
        score=0.8,
        expanded_text="V1.0 版本售价10元。",
    )
    assert detect_doc_db_conflicts([chunk_v10], [db_eq], project_context=sf_ctx) == []


# 4. Citations 等价单位换算不误报 ungrounded_numbers + Pack 货币 + 拒答短语单一真源
def test_citations_unit_equivalent_grounding_and_unified_refusal_phrases() -> None:
    sf_ctx = load_project_context("demo_starfield", base_dir=BASE_DIR)
    db_item = DBEvidenceItem(
        index=1,
        tool_name="db.query_table",
        table_name="sx_mall_offer",
        rows=[{"cfg_k": 1001, "rf_s": 3600, "fen_n": 1700, "crit_bp": 1500, "gain_pm": 1270}],
        row_count=1,
    )
    chunk = RetrievedChunkRef(index=1, doc_id="shop.md", score=0.9, expanded_text="基础售价500星铢。")

    res_ok = validate_and_extract_citations(
        "刷新间隔为1小时，售价17元，暴击率15%，增益1.27倍 [DB1]；商城定价500星铢 [1]。",
        chunks=[chunk],
        db_evidence=[db_item],
        project_context=sf_ctx,
    )
    assert res_ok.ungrounded_numbers == []

    res_bad = validate_and_extract_citations(
        "商城定价999星铢且送88晶核 [1]。",
        chunks=[chunk],
        db_evidence=[],
        project_context=sf_ctx,
    )
    assert res_bad.ungrounded_numbers == ["999星铢", "88晶核"]

    # 拒答短语单一真源 + Pack 扩展短语
    assert eval_constants.STRONG_REFUSAL_PHRASES is refusal_phrases.STRONG_REFUSAL_PHRASES
    assert eval_constants.WEAK_REFUSAL_PHRASES is refusal_phrases.WEAK_REFUSAL_PHRASES
    assert detect_generation_refusal("无法从现有资料确认该数值。", evidence_policy=sf_ctx.evidence_policy) is True


# 5. DB 离线降级显式透传至最终 Prompt（Fast + Deep）与 Golden QA 跨版本/环境不短路
@pytest.mark.asyncio
async def test_db_offline_degradation_prompt_passthrough_and_golden_scope_guard() -> None:
    sf_ctx = load_project_context("demo_starfield", base_dir=BASE_DIR)
    doc_client = _SimpleMCPClient(
        "doc_mcp",
        "doc",
        {
            "doc.search_game_docs": {
                "expand_mode": "section",
                "top1_score": 0.9,
                "chunks": [
                    {
                        "index": 1,
                        "doc_id": "shop.md",
                        "score": 0.9,
                        "expanded_text": "星域礼包文档示例售价17元。",
                    }
                ],
            },
            "doc.search_golden_qa": {
                "hits": [
                    {
                        "qa_id": "gqa_v10",
                        "question": "查一下 sx_mall_offer 表配置",
                        "verified_answer": "V1.0 历史口径售价 10 元。",
                        "similarity": 0.99,
                        "status": "active",
                        "is_stale": False,
                        "project_id": "demo_starfield",
                        "data_version": "V1.0",
                        "environment": "staging",
                    }
                ]
            },
        },
    )
    # 仅注册 doc_mcp（db_mcp 离线）
    registry = MCPRegistry(clients={"doc_mcp": doc_client})
    await registry.connect_all(strict=True)

    llm = _CaptureLLMClient(stream_text="当前数据库暂不可用，文档参考售价17元 [1]。")
    settings = LLMAppSettings(
        DEEPSEEK_API_KEY="sk-test",
        PROJECT_PACK="demo_starfield",
        project_context=sf_ctx,
        GOLDEN_QA_DIRECT_RETURN_ENABLED=True,
        GOLDEN_QA_DIRECT_RETURN_THRESHOLD=0.95,
    )
    factory = LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm})
    orch = ChatOrchestrator(mcp_registry=registry, llm_factory=factory, settings=settings)

    # 5a) Fast 模式：db_mcp 离线降级 -> 必须不走 Golden QA 短路，且最终 Prompt 显式包含降级提示
    resp_fast = await orch.run(ChatRequest(question="查一下 sx_mall_offer 表配置", mode=ChatMode.FAST))
    assert resp_fast.trace.fast_path == ""
    assert resp_fast.trace.db_degraded_reason != ""
    assert resp_fast.trace.project_id == "demo_starfield"
    assert resp_fast.trace.pack_hash == sf_ctx.pack_hash
    assert llm.stream_calls == 1
    sent_system = llm.captured_stream_messages[0][0].content
    sent_user = llm.captured_stream_messages[0][-1].content
    assert "数据库只读服务当前不可用" in sent_system
    assert "=== 【数据源降级提示（数据库当前不可用）】 ===" in sent_user

    # 5b) Deep 模式：Golden QA 跨版本（V1.0 vs V1.2）即使在普通 doc_only 问题也不短路
    llm_deep = _CaptureLLMClient(
        generate_responses=[
            LLMResponse(
                text=json.dumps(
                    {
                        "route": "doc_only",
                        "standalone_query": "V1.2 星域礼包玩法规则是什么？",
                        "doc_queries": ["星域礼包玩法规则"],
                        "db_intent": "",
                        "need_clarify": False,
                        "clarify_question": "",
                    },
                    ensure_ascii=False,
                )
            ),
            LLMResponse(text="SUFFICIENT"),
        ],
        stream_text="星域礼包规则说明 [1]。",
    )
    orch_deep = ChatOrchestrator(
        mcp_registry=registry,
        llm_factory=LLMClientFactory(settings=settings, clients={LLMProvider.DEEPSEEK: llm_deep}),
        settings=settings,
    )
    resp_deep = await orch_deep.run(ChatRequest(question="V1.2 星域礼包玩法规则是什么？", mode=ChatMode.DEEP))
    assert resp_deep.trace.fast_path == ""
    assert llm_deep.stream_calls == 1


# 6. db_mcp ToolError 包装与标准 MCP 契约字段校验
@pytest.mark.asyncio
async def test_db_mcp_tool_error_and_contract_metadata() -> None:
    async def _raise_guard() -> None:
        raise SQLGuardViolationError("禁止执行 DROP 语句")

    async def _raise_not_found() -> None:
        raise TableNotFoundError("starfield_cfg", "sx_missing")

    async def _raise_unexpected() -> None:
        raise RuntimeError("socket reset")

    with pytest.raises(ToolError, match=r"\[sql_guard_violation\]"):
        await _invoke_db_tool("db.execute_readonly_sql", _raise_guard())
    with pytest.raises(ToolError, match=r"\[table_not_found\]"):
        await _invoke_db_tool("db.describe_table", _raise_not_found())
    with pytest.raises(ToolError, match=r"\[db_internal_error\]"):
        await _invoke_db_tool("db.query_table", _raise_unexpected())

    sf_ctx = load_project_context("demo_starfield", base_dir=BASE_DIR)
    db_settings = DBMCPSettings(
        MYSQL_DATABASE="starfield_cfg",
        ALLOWED_DATABASES=("starfield_cfg",),
        PROJECT_PACK="demo_starfield",
        project_context=sf_ctx,
    )
    adapter = MockMySQLAdapter()
    app = create_app(settings=db_settings, adapter=adapter)
    with TestClient(app) as client:
        ok_body = client.get("/health").json()
        assert ok_body["service_role"] == "db_readonly"
        assert ok_body["read_only"] is True
        assert ok_body["dialect"] == "mysql"
        assert ok_body["project_id"] == "demo_starfield"
        assert ok_body["data_version"] == "V1.2"
        assert ok_body["schema_fingerprint"] == sf_ctx.schema_fingerprint
        assert ok_body["unavailable_reason"] == ""

        adapter.health_result = (False, "", "mysql connection refused")
        deg_body = client.get("/health").json()
        assert deg_body["status"] == "degraded"
        assert deg_body["unavailable_reason"] == "mysql connection refused"
