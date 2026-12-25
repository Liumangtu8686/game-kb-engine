"""llm_app FastAPI 应用入口（生命周期管理、多路由挂载与静态工作台托管）。"""
from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import uuid
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel, Field
import uvicorn

from apps.workbench.api.assets_router import router as assets_router
from apps.workbench.api.chat_router import create_chat_router
from apps.workbench.api.env_config_router import router as env_config_router
from apps.workbench.api.eval_lab_router import router as eval_lab_router
from apps.workbench.api.eval_router import router as eval_router
from apps.workbench.api.evolution_router import router as evolution_router
from apps.workbench.api.feedback_events_router import (
    admin_feedback_events_router,
    user_feedback_events_router,
)
from apps.workbench.api.feedback_router import router as feedback_router
from apps.workbench.api.ingestion_router import router as ingestion_router
from apps.workbench.api.releases_router import (
    admin_releases_router,
    chat_release_router,
)
from apps.workbench.api.retrieval_config_router import router as retrieval_config_router
from apps.workbench.auth import log_auth_startup_warning
from apps.workbench.feedback.events_store import FeedbackEventsService
from apps.workbench.releases.service import ReleaseManagerService
from engine.config import (
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_HTTP_TIMEOUT_SEC,
    DEFAULT_VECTOR_BACKEND,
    LLMAppSettings,
    StorageBackend,
)
from apps.workbench.env_config_service import EnvConfigService
from apps.workbench.startup_checks import verify_downstream_project_handshakes
from engine.eval.judge import LLMEvalJudge
from engine.eval.pg_eval_store import PostgresEvalReportStore
from engine.eval.runner import BaseEvalStore, EvalRunner, LocalEvalReportStore
from apps.workbench.eval_lab.dataset_service import DatasetLabService, JsonlDatasetRepository
from apps.workbench.eval_lab.experiment_store import LocalExperimentStore
from apps.workbench.eval_lab.pg_experiment_store import PostgresExperimentStore
from apps.workbench.eval_lab.retrieval_client import HttpRetrievalEvalClient
from apps.workbench.eval_lab.service import EvalLabService
from engine.evolution import (
    EvolutionService,
    FileTeamMemoryStore,
    JsonlKnowledgeGapStore,
    YamlSQLExampleStore,
)
from engine.exceptions import LLMAppError
from apps.workbench.feedback.badcase_store import BaseBadcaseStore, LocalBadcaseStore
from apps.workbench.feedback.pg_badcase_store import PostgresBadcaseStore
from apps.workbench.feedback.pg_golden_qa_store import BaseGoldenQAWriter, PostgresGoldenQAWriter
from apps.workbench.feedback.pg_retrieval_config_store import (
    BaseRetrievalConfigWriter,
    PostgresRetrievalConfigWriter,
)
from apps.workbench.feedback.service import FeedbackService
from apps.workbench.ingestion_workbench.pg_draft_store import (
    BaseDraftWorkbenchStore,
    LocalDraftWorkbenchStore,
    PostgresDraftWorkbenchStore,
)
from apps.workbench.ingestion_workbench.service import IngestionWorkbenchService
from engine.llm.factory import LLMClientFactory
from engine.mcp_client.registry import MCPRegistry
from engine.orchestration.engine import ChatOrchestrator
from engine.pg_pool import PGPoolManager
from engine.schemas import LLMMessage, LLMResponse, ProviderRuntimeConfig

logger = logging.getLogger(__name__)
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _is_loopback_url(url: str) -> bool:
    """判断目标 URL 是否指向本机回环地址，避免本地 Admin 调用误走系统代理。"""
    host = (httpx.URL(url).host or "").lower()
    return host in _LOOPBACK_HOSTS


class AppHealthResponse(BaseModel):
    """GET /health 响应结构。"""

    status: str = "ok"
    service: str = "llm_app"
    project_id: str = ""
    pack_version: str = ""
    pack_hash: str = ""
    environment: str = ""
    data_version: str = ""
    active_release_id: str = ""
    db_enabled: bool = False
    db_degraded_reason: str = ""
    mcp_servers: dict[str, bool] = Field(default_factory=dict)
    mcp_circuits: dict[str, str] = Field(default_factory=dict)
    mcp_tools: list[str] = Field(default_factory=list)
    tool_count: int = 0
    vector_backend: str = DEFAULT_VECTOR_BACKEND
    loaded_revision: int = 0
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    doc_count: int = 0
    chunk_count: int = 0
    retrieval_online: bool = False


def _build_judge_client_factory(llm_factory: LLMClientFactory):
    """构造供 LLMEvalJudge 使用的最小客户端适配器工厂。"""

    class _JudgeClientAdapter:
        def __init__(self, provider_cfg: ProviderRuntimeConfig) -> None:
            self._resolved = llm_factory.resolve_config(provider_cfg)
            self._client = llm_factory.get_client(self._resolved.provider)

        async def generate(
            self,
            messages: list[LLMMessage],
            config: ProviderRuntimeConfig,
        ) -> LLMResponse:
            resolved = llm_factory.resolve_config(config)
            return await self._client.generate(messages=messages, config=resolved)

    return _JudgeClientAdapter


def _register_static_assets(app: FastAPI, settings: LLMAppSettings) -> None:
    """挂载原生模块化前端（/ 与 /css、/js 静态资源）。"""
    web_dir = settings.web_dir
    css_dir = web_dir / "css"
    js_dir = web_dir / "js"
    if css_dir.exists():
        app.mount("/css", StaticFiles(directory=str(css_dir)), name="web_css")
    if js_dir.exists():
        app.mount("/js", StaticFiles(directory=str(js_dir)), name="web_js")

    def _serve_index_file() -> FileResponse:
        index_path = web_dir / "index.html"
        if not index_path.exists():
            raise LLMAppError("前端页面 index.html 不存在", code="web_missing", status_code=404)
        return FileResponse(index_path)

    @app.get("/", include_in_schema=False)
    async def serve_index() -> FileResponse:
        return _serve_index_file()

    @app.get("/chat", include_in_schema=False)
    async def serve_chat_page() -> FileResponse:
        return _serve_index_file()

    @app.get("/workbench", include_in_schema=False)
    async def serve_workbench_page() -> FileResponse:
        return _serve_index_file()


def _configure_logging() -> None:
    """确保无论直接启动还是 uvicorn 导入启动均输出带文件行号的精准定位日志。"""
    root_logger = logging.getLogger()
    if not root_logger.handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s [%(name)s:%(lineno)d] %(message)s",
        )


def _register_exception_handlers(app: FastAPI) -> None:
    """注册领域异常与未捕获异常统一响应处理器（带 request_id 与精准日志定位）。"""

    @app.exception_handler(LLMAppError)
    async def handle_domain_error(request: Request, exc: LLMAppError) -> JSONResponse:
        req_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex[:12]
        logger.warning(
            "domain_error request_id=%s method=%s path=%s code=%s status=%d msg=%s",
            req_id,
            request.method,
            request.url.path,
            exc.code,
            exc.status_code,
            exc.message,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message, "request_id": req_id},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        req_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex[:12]
        logger.exception(
            "unhandled_error request_id=%s method=%s path=%s err=%s",
            req_id,
            request.method,
            request.url.path,
            exc,
        )
        return JSONResponse(
            status_code=500,
            content={
                "code": "internal_error",
                "message": f"服务内部异常（request_id={req_id}）",
                "request_id": req_id,
            },
        )


def _build_lifespan(
    resolved_mcp: MCPRegistry,
    resolved_http: httpx.AsyncClient,
    owns_http_client: bool,
    port: int,
    pg_pool: PGPoolManager | None = None,
    evolution_service: EvolutionService | None = None,
    settings: LLMAppSettings | None = None,
):
    """构造 FastAPI 生命周期管理器（管理 MCP 会话、PG 连接池与异步 HTTP 连接池）。"""

    @asynccontextmanager
    async def lifespan(_app_inst: FastAPI) -> AsyncIterator[None]:
        if pg_pool is not None:
            await pg_pool.open_async()
        await resolved_mcp.connect_all(strict=False)
        if settings is not None and settings.project_context is not None:
            await verify_downstream_project_handshakes(settings, resolved_http, resolved_mcp)
        log_auth_startup_warning(settings)
        logger.info(
            "workbench started port=%d project_id=%s mcp_tools=%d",
            port,
            settings.project_id if settings else "",
            len(resolved_mcp.list_tools()),
        )
        try:
            yield
        finally:
            await resolved_mcp.close_all()
            if evolution_service is not None:
                await evolution_service.close()
            if pg_pool is not None:
                await pg_pool.close_all()
            if owns_http_client:
                await resolved_http.aclose()

    return lifespan


def _build_storage_components(
    settings: LLMAppSettings,
) -> tuple[
    BaseEvalStore,
    BaseBadcaseStore,
    BaseGoldenQAWriter | None,
    BaseRetrievalConfigWriter | None,
    BaseDraftWorkbenchStore,
    PGPoolManager | None,
]:
    """按 STORAGE_BACKEND 装配本地或 PostgreSQL Single-Writer 存储组件。"""
    if settings.storage_backend == StorageBackend.POSTGRES:
        pg_pool = PGPoolManager(
            dsn=settings.database_url,
            min_size=settings.pg_pool_min_size,
            max_size=settings.pg_pool_max_size,
            connect_timeout=settings.pg_connect_timeout_sec,
        )
        return (
            PostgresEvalReportStore(pg_pool=pg_pool),
            PostgresBadcaseStore(pg_pool=pg_pool),
            PostgresGoldenQAWriter(pg_pool=pg_pool),
            PostgresRetrievalConfigWriter(
                pg_pool=pg_pool,
                default_refusal_threshold=settings.refusal_top1_threshold,
            ),
            PostgresDraftWorkbenchStore(pg_pool=pg_pool),
            pg_pool,
        )
    return (
        LocalEvalReportStore(settings.eval_e2e_runs_dir),
        LocalBadcaseStore(settings.badcases_path),
        None,
        None,
        LocalDraftWorkbenchStore(settings.workbench_state_path),
        None,
    )


def _register_health_route(
    app: FastAPI,
    resolved_mcp: MCPRegistry,
    ingestion_service: IngestionWorkbenchService,
    settings: LLMAppSettings,
) -> None:
    """挂载健康检查端点（含 kb_state 与 retrieval_mcp 在线状态聚合）。"""

    @app.get("/health", response_model=AppHealthResponse)
    async def health() -> AppHealthResponse:
        mcp_servers = await resolved_mcp.health_check()
        tools = [spec.name for spec in resolved_mcp.list_tools()]
        kb = await ingestion_service.get_kb_state()
        release_svc: ReleaseManagerService | None = getattr(app.state, "release_service", None)
        active_ptr = release_svc.get_active_pointer() if release_svc else None
        return AppHealthResponse(
            project_id=settings.project_id,
            pack_version=settings.pack_version,
            pack_hash=settings.pack_hash,
            environment=settings.environment,
            data_version=settings.project_context.manifest.data_version if settings.project_context else "",
            active_release_id=active_ptr.active_release_id if active_ptr else "",
            db_enabled=settings.project_context.db_enabled if settings.project_context else False,
            db_degraded_reason=(
                resolved_mcp.get_domain_degraded_reason("db")
                if hasattr(resolved_mcp, "get_domain_degraded_reason")
                else ""
            ),
            mcp_servers=mcp_servers,
            mcp_circuits=resolved_mcp.get_circuit_status(),
            mcp_tools=tools,
            tool_count=len(tools),
            vector_backend=kb.vector_backend,
            loaded_revision=kb.revision,
            embedding_model=kb.embedding_model,
            doc_count=kb.doc_count,
            chunk_count=kb.chunk_count,
            retrieval_online=kb.retrieval_online,
        )


def _mount_routers(
    app: FastAPI,
    resolved_mcp: MCPRegistry,
    orchestrator: ChatOrchestrator,
    resolved_settings: LLMAppSettings,
    ingestion_service: IngestionWorkbenchService,
) -> None:
    """统一注册异常处理器、健康检查、API 路由与静态前端。"""
    _register_exception_handlers(app)
    _register_health_route(app, resolved_mcp, ingestion_service, resolved_settings)
    app.include_router(create_chat_router(orchestrator, resolved_settings))
    app.include_router(chat_release_router)
    app.include_router(user_feedback_events_router)
    app.include_router(admin_releases_router)
    app.include_router(admin_feedback_events_router)
    app.include_router(eval_router)
    app.include_router(eval_lab_router)
    app.include_router(evolution_router)
    app.include_router(feedback_router)
    app.include_router(ingestion_router)
    app.include_router(retrieval_config_router)
    app.include_router(env_config_router)
    app.include_router(assets_router)
    _register_static_assets(app, resolved_settings)


def _build_eval_lab_services(
    settings: LLMAppSettings,
    http_client: httpx.AsyncClient,
    config_writer: BaseRetrievalConfigWriter | None,
    pg_pool: PGPoolManager | None,
) -> tuple[DatasetLabService, EvalLabService]:
    """装配离线评测实验室服务（支持 PG 与 Local 回退）。"""
    dataset_repo = JsonlDatasetRepository(
        dataset_path=settings.eval_dataset_path,
        backup_path=settings.eval_dataset_backup_path,
    )
    retrieval_client = HttpRetrievalEvalClient(http_client=http_client, settings=settings)
    exp_store = (
        PostgresExperimentStore(pg_pool=pg_pool)
        if pg_pool is not None
        else LocalExperimentStore(
            experiments_path=settings.eval_experiments_path,
            sandbox_jobs_path=settings.sandbox_jobs_path,
        )
    )
    return (
        DatasetLabService(repo=dataset_repo, client=retrieval_client),
        EvalLabService(
            dataset_repo=dataset_repo,
            experiment_store=exp_store,
            retrieval_client=retrieval_client,
            config_writer=config_writer,
        ),
    )


def create_app(
    settings: LLMAppSettings | None = None,
    mcp_registry: MCPRegistry | None = None,
    llm_factory: LLMClientFactory | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    """创建并装配完整的 llm_app FastAPI 实例。"""
    _configure_logging()
    resolved_settings = settings or LLMAppSettings()
    resolved_mcp = mcp_registry or MCPRegistry(
        config_path=resolved_settings.mcp_servers_yaml,
        cb_failure_threshold=resolved_settings.mcp_cb_failure_threshold,
        cb_recovery_sec=resolved_settings.mcp_cb_recovery_sec,
    )
    resolved_llm = llm_factory or LLMClientFactory(settings=resolved_settings)
    owns_http_client = http_client is None
    resolved_http = http_client or httpx.AsyncClient(
        timeout=DEFAULT_HTTP_TIMEOUT_SEC,
        trust_env=not _is_loopback_url(resolved_settings.retrieval_mcp_admin_url),
    )

    report_store, badcase_store, golden_writer, config_writer, draft_store, pg_pool = (
        _build_storage_components(resolved_settings)
    )
    evolution_service = EvolutionService(
        team_memory_store=FileTeamMemoryStore(
            resolved_settings.team_memory_path,
            warn_chars=resolved_settings.team_memory_warn_chars,
        ),
        sql_example_store=YamlSQLExampleStore(
            resolved_settings.sql_examples_path,
            rerank_url=resolved_settings.local_rerank_url,
            rerank_model=resolved_settings.local_rerank_model,
            rerank_timeout_sec=resolved_settings.local_rerank_timeout_sec,
        ),
        gap_store=JsonlKnowledgeGapStore(resolved_settings.knowledge_gaps_path),
        settings=resolved_settings,
    )
    orchestrator = ChatOrchestrator(
        resolved_mcp,
        resolved_llm,
        resolved_settings,
        evolution_service=evolution_service,
    )
    eval_runner = EvalRunner(
        chat_fn=orchestrator.run,
        report_store=report_store,
        settings=resolved_settings,
        judge=LLMEvalJudge(_build_judge_client_factory(resolved_llm)),
    )
    release_service = ReleaseManagerService(settings=resolved_settings)

    def _active_release_id() -> str:
        ptr = release_service.get_active_pointer()
        return ptr.active_release_id if ptr else ""

    feedback_service = FeedbackService(
        badcase_store=badcase_store,
        http_client=resolved_http,
        settings=resolved_settings,
        golden_qa_writer=golden_writer,
        retrieval_config_writer=config_writer,
        release_id_getter=_active_release_id,
    )
    feedback_events_service = FeedbackEventsService(
        settings=resolved_settings,
        release_id_getter=_active_release_id,
    )
    ingestion_service = IngestionWorkbenchService(
        store=draft_store,
        http_client=resolved_http,
        settings=resolved_settings,
    )

    app = FastAPI(
        title="doc-rag-workbench",
        version="2.0.0",
        lifespan=_build_lifespan(
            resolved_mcp,
            resolved_http,
            owns_http_client,
            resolved_settings.port,
            pg_pool=pg_pool,
            evolution_service=evolution_service,
            settings=resolved_settings,
        ),
    )
    app.state.settings = resolved_settings
    app.state.mcp_registry = resolved_mcp
    app.state.llm_factory = resolved_llm
    app.state.orchestrator = orchestrator
    app.state.evolution_service = evolution_service
    app.state.eval_runner = eval_runner
    app.state.feedback_service = feedback_service
    app.state.feedback_events_service = feedback_events_service
    app.state.release_service = release_service
    app.state.ingestion_service = ingestion_service
    app.state.dataset_lab_service, app.state.eval_lab_service = _build_eval_lab_services(
        resolved_settings, resolved_http, config_writer, pg_pool,
    )
    app.state.env_config_service = EnvConfigService(settings=resolved_settings)

    _mount_routers(app, resolved_mcp, orchestrator, resolved_settings, ingestion_service)
    return app


app = create_app()


if __name__ == "__main__":
    cfg = LLMAppSettings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run("apps.workbench.main:app", host=cfg.host, port=cfg.port, reload=False)
