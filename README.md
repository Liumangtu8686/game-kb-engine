# doc-rag-workbench — 通用游戏知识库引擎 + 可插拔 Project Pack 架构

[![CI](https://github.com/Liumangtu8686/game-kb-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/Liumangtu8686/game-kb-engine/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

一套面向游戏策划文档与只读线上配置库的**通用 RAG 问答、多源冲突检测与离线评测工作台**。系统已拆分为 **「通用引擎 `engine/` + 可插拔项目适配包 `packs/` + 轻量工作台 `apps/workbench/`」**：新游戏接入只需新增 Project Pack 配置（YAML + 词典 + Schema 清单 + 评测集），常见接入无需修改通用引擎源码。

---

## 一、架构分层

```mermaid
flowchart TB
    subgraph Clients["前端两层入口（不放多项目下拉框，仅只读展示当前 Pack 与 active_release）"]
        ChatUI["/chat 普通问答端<br/>只读 active_release.json + 点踩反馈"]
        AdminUI["/workbench 研发调参端<br/>调参 / 入库 / 评测 / 发布回滚 / 反馈审核"]
    end

    subgraph App["apps/workbench/ (:8800)"]
        Auth["auth.py 两层鉴权<br/>X-Admin-Token / 网关身份头 / 可插拔 SSO Protocol"]
        ChatAPI["/api/chat/* & /api/feedback/events"]
        AdminAPI["/api/admin/* (releases / feedback / eval / ingestion / config)"]
        RelSvc["releases/ 发布快照与回滚<br/>var/&lt;project_id&gt;/draft -> releases -> active_release.json"]
        FbSvc["feedback/ 隔离只追加反馈池<br/>var/&lt;project_id&gt;/feedback/feedback_events.jsonl"]
    end

    subgraph Engine["engine/ 通用引擎（零项目硬编码）"]
        PackLoader["pack_loader/ 只读 ProjectContext<br/>零反向导入 · 跨服务 project_id 握手校验"]
        Orch["orchestration/ Fast & Deep 双车道<br/>三层 Prompt · 统一 QueryPlan · Golden QA 范围守卫"]
        Conflict["conflict_checker/ 单位归一化与多行实体对齐"]
        Eval["eval/ 端到端与离线检索评测"]
        Ingest["ingestion/ 增量清洗切块 Worker"]
    end

    subgraph MCP["独立只读 MCP 工具底座"]
        DocMCP["doc-mcp (:8790)<br/>engine/retrieval/retrieval_mcp<br/>独立 jieba.Tokenizer + pgvector / BM25"]
        DBMCP["db-mcp (:8791, 可选)<br/>engine/db_mcp<br/>只读 MySQL + 统一 ToolError & 标准证据信封"]
    end

    subgraph Packs["packs/ 可插拔项目适配包"]
        Starfield["packs/demo_starfield/<br/>100 张 sx_* 表 + V1.0~V1.2 文档"]
        DocOnly["packs/demo_doc_only/<br/>纯文档模式 (db_enabled: false)"]
        Template["packs/_template/ + scripts/bootstrap_pack.py"]
    end

    ChatUI --> ChatAPI
    AdminUI --> Auth --> AdminAPI
    ChatAPI --> Orch
    ChatAPI -.自动异常捕获.-> FbSvc
    AdminAPI --> RelSvc & FbSvc & Eval
    Orch -- MCP --> DocMCP
    Orch -- MCP (db_enabled=true) --> DBMCP
    PackLoader --> Packs
    Orch & DocMCP & DBMCP & Ingest -.启动握手校验.-> PackLoader
```

---

## 二、快速启动与 `PROJECT_PACK` 项目切换

### 1. 安装依赖并复制环境变量模板

以下命令在仓库根目录的 PowerShell 中执行。本地开发环境使用 Python 3.10+。

```powershell
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
Copy-Item .env.example .env
```

按需填写 LLM API Key（如 `DEEPSEEK_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY`）以及线上精排所需的 `SILICONFLOW_API_KEY` 或 `RERANK_API_KEY`。首次向量编码或本地精排需要下载模型，也可提前配置本地模型缓存。

> **首次上手两种验收目标：**
> - **目标 A（仅体验界面与配置发布/回滚）**：保持 `.env` 默认 `STORAGE_BACKEND=local` 即可一键启动，打开 `/chat`、`/workbench` 及 `/health`。
> - **目标 B（完整文档入库 + 有引用问答 + 双 Pack 检索隔离）**：按下方「PostgreSQL 16 + pgvector」小节初始化独立 PG 库，将 `STORAGE_BACKEND=postgres` 并填写 `DATABASE_URL`，再执行文档入库（或通过 `/workbench` 上传/审批）。Pack 开关与目录由 `packs/<id>/manifest.yaml`（`db_enabled`）、`project.yaml`（`doc_source_dir`）与 `retrieval.yaml`（模型/命名空间）控制。

> **本地演示鉴权说明（避免首次启动被 401 卡住）：**
> - `.env.example` 默认 `WORKBENCH_ADMIN_TOKEN=` 为空、`WORKBENCH_TRUST_GATEWAY_HEADERS=false`、`WORKBENCH_ALLOW_INSECURE_LOCAL_DEV=true`，且服务监听 `127.0.0.1`。此组合允许本机单人体验 `/workbench` 的管理操作。
> - **团队共享或生产部署**时，将 `WORKBENCH_ALLOW_INSECURE_LOCAL_DEV=false`，设置强随机 `WORKBENCH_ADMIN_TOKEN=<strong-secret>` 或开启 `WORKBENCH_TRUST_GATEWAY_HEADERS=true` 对接可信网关 `X-Auth-User` / `X-Auth-Role`。管理接口及管理类写操作会拦截未授权访问。检索服务的 Admin API 使用独立的 `RETRIEVAL_MCP_ADMIN_TOKEN`，也应按部署场景配置。

### 2. 通过 `PROJECT_PACK` 切换项目（重启生效）

本系统采用 **「单实例单 Pack（重启切换）+ `var/<project_id>/` 应用运行态目录隔离 + 每 Pack 独立 PostgreSQL 库」**。前端顶部只读展示当前 `project_id`、Pack 版本与 `active_release`。进程环境变量优先于 `.env`，关闭旧服务后再切换 Pack。

```powershell
# 模式 A：纯文档模式（db_enabled: false，启动跳过 db_mcp 握手）
$env:PROJECT_PACK = "packs/demo_doc_only"
.\start_all.ps1

# 模式 B：文档 + 100 张只读 MySQL 配置表（在关闭模式 A 后执行）
$env:PROJECT_PACK = "packs/demo_starfield"
.\start_all.ps1
```

`start_all.bat` 调用同一个 PowerShell 启动器。启动器根据 Pack 决定是否拉起 `engine.db_mcp.server`，并依次启动 `local_rerank_server:app`、`engine.retrieval.retrieval_mcp.server` 和 `apps.workbench.main:app`（端口分别为 8795、8790、8800，DB MCP 为 8791）。自定义 MCP 端口时同时调整 `RETRIEVAL_MCP_URL` 和 `apps/workbench/mcp_servers.yaml` 中对应的 URL。

- 无效的 Pack 配置、必需的 retrieval MCP `/health` 不可达或下游 `project_id` 不匹配均会拒启。启用 DB 的 Pack 校验可达的 DB MCP 身份。当前 Workbench 将 DB MCP 失联视为可降级场景，MySQL 不可用时也可通过文档回答并提示数据库降级。纯文档 Pack 跳过 DB MCP 握手。
- 默认 `STORAGE_BACKEND=local` 可以检查服务及界面，检索使用历史 Chroma 后端（根目录索引）。启动器首次为当前 Pack 在 `var/<project_id>/data_store/parents.json` 创建空父块清单，保留已有清单；手动启动 local 服务时也需准备该文件。正式跨 Pack 检索演示请使用 `STORAGE_BACKEND=postgres` 和每 Pack 独立 PG 库。
- `demo_doc_only` 提供纯文档配置骨架，其 `docs/` 需要自行添加 Markdown；`demo_starfield` 自带 24 篇文档与 30 张配图，位于 `packs/demo_starfield/knowledge/`。启动并不会自动构建向量索引或发布快照。首次 `/health` 的 `active_release_id` 为空属正常。
- 入库路径默认来自当前 Pack 的 `project.yaml`，启动器在未显式配置 `DOC_ASSETS_DIRS` 时也使用该路径。手动启动各服务时请按 Pack 设置 `DOC_ASSETS_DIRS`。
- 演示 MySQL SQL 种子需要独立初始化，将只读账号与 `MYSQL_HOST`、`MYSQL_PORT`、`MYSQL_USER`、`MYSQL_PASSWORD`、`MYSQL_DATABASE`、`ALLOWED_DATABASES` 配置到 `.env`。见 [Starfield 模拟资料包](packs/demo_starfield/README.md#可选独立测试mysql导入与只读账号)。

#### PostgreSQL 16 + pgvector（可选，完整入库演示需要）

以 `demo_starfield` 为例，安装 Docker Compose 后，在 `.env` 中设置 `STORAGE_BACKEND=postgres`、`POSTGRES_DB=doc_rag_starfield`、`POSTGRES_USER=doc_rag`、实际 `POSTGRES_PASSWORD`，并填写同一数据库的 `DATABASE_URL`（宿主端口默认 5433）。在独立的目标演示库执行以下命令。

```powershell
docker compose up -d
docker compose exec db pg_isready -U doc_rag -d doc_rag_starfield
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Get-ChildItem sql/00[1-5]_*.sql | Sort-Object Name | ForEach-Object {
    Get-Content $_.FullName -Raw -Encoding UTF8 | docker compose exec -T db psql -U doc_rag -d doc_rag_starfield -v ON_ERROR_STOP=1
    if ($LASTEXITCODE -ne 0) { throw "Migration failed: $($_.Name)" }
}
.venv\Scripts\python.exe scripts/init_pgvector_hnsw.py --pack packs/demo_starfield
# 确认 DDL 后，从 .env 注入 DATABASE_URL 并执行
.venv\Scripts\python.exe -m dotenv run -- .venv\Scripts\python.exe scripts/init_pgvector_hnsw.py --pack packs/demo_starfield --apply
```

切换到 `demo_doc_only` 时，为它创建独立 PG 库（如 `doc_rag_doc_only`），同步更新 `POSTGRES_DB`、`DATABASE_URL` 与上面的目标库、`--pack` 参数后重新执行迁移。已有 Compose 数据卷时，更改 `POSTGRES_DB` 不会自动建库。

启动对应服务后，可用 `.venv\Scripts\python.exe -m engine.ingestion.cli --qa-only` 检查当前 Pack 的 Markdown；配置好 PG 与嵌入模型后，以 `.venv\Scripts\python.exe -m engine.ingestion.cli --vector-backend pgvector` 执行增量入库。

### 3. 访问入口

- **普通问答端**：`http://127.0.0.1:8800/chat`（仅只读 `active_release.json`、进行问答与 👍/👎 点踩反馈）
- **研发工作台**：`http://127.0.0.1:8800/workbench`（文档清洗切块、离线评测、错题本审核、固化发布与一键回滚）
- **只读身份与健康状态**：`http://127.0.0.1:8800/health`（`project_id`、`pack_version`、`pack_hash`、`environment`、`data_version`、`db_enabled`、`active_release_id`）

### 4. 新游戏接入工具（只读幂等初始化）

```powershell
# 首次扫描只读元数据并生成 Project Pack 骨架（不写入演示种子）
.venv\Scripts\python.exe scripts/bootstrap_pack.py --project-id my_game --display-name "我的新游" --db-enabled --database my_game_cfg

# 后续表结构演进时重复运行：100% 保留人工维护的词典/别名/单位映射，并输出结构化 Schema Diff
.venv\Scripts\python.exe scripts/bootstrap_pack.py --project-id my_game --from-manifest new_manifest.json --dry-run
```

---

## 三、核心设计取舍：Why not over-engineer in v1

| 设计决策 | v1 落地做法 | 为什么不过度设计（留给 v2） |
| --- | --- | --- |
| **项目隔离模型** | 单实例单 Pack（`PROJECT_PACK` 重启切换）+ `var/<project_id>/` + 独立 PG 库 | 每实例配置独立数据源，避免一次性重写 `001~005` 全部表为 `(project_id, ...)` 联合主键与全链路租户过滤。 |
| **权限体系** | `/chat` 与 `/workbench` 路由硬隔离 + `WORKBENCH_ADMIN_TOKEN` / 网关头 + 可插拔 `BaseIdentityProvider` Protocol | 满足开源零门槛启动与团队内网防误改，同时预留飞书/企微/OIDC SSO 接入点，不引入重型 RBAC 用户表与多级审批流。 |
| **调参固化与防污染** | `draft/` → 评测对比 → 不可变 `releases/<id>/` → `active_release.json` 一键回滚；反馈池只追加 `feedback_events.jsonl` | 用透明 JSON 文件即实现完整审计、区分查询期/入库期（强制 `kb_revision` 递增）与防脏数据污染线上知识库，不引入重型配置中心。 |
| **编排框架** | 原生 Python `asyncio` + 官方 SDK（FastAPI / FastMCP / httpx / openai / google-genai） | 拒绝引入 LangChain / LangGraph 黑盒抽象，所有路由、Prompt 组装、证据校验与流式 SSE 完全可控、易单测、易排障。 |

---

## 四、典型工程 Bug 修复前后对比

### 1. 单位换算与冲突检测防误报（`engine/conflict_checker/unit_normalizer.py`）
- **修复前**：
  1. `_same_numeric_with_unit` 在数值相等时直接跳过单位校验，导致配置表 `1 秒` 与文档 `1 小时` 被误判为“一致”漏报冲突。
  2. `_col_unit_hint` 使用子串 `"min" in col.lower()`，将 `admin_price`、`min_level` 误判为“分钟”。
  3. 仅比较 `db_vals[0]` 与 `doc_vals[0]`，多行商品表极易错行误报；且 `citations.py` 对 `rf_s=3600` 回答为 `1 小时` 误报 `ungrounded_numbers`。
- **修复后**：
  1. 引入严格量纲归一器（`second` / `ratio` / `yuan` 等），数字相等但量纲不同（`1 小时` vs `1 秒`）必定判冲突；等价单位（`1700 分 == 17 元`、`3600 秒 == 1 小时`、`1500 万分比 == 15%`、`1270 千分比 == 1.27 倍`）在冲突检测与引用核查双链路均准确对齐、零误报。
  2. 列单位推断改用 `TABLE_MANIFEST` 列元数据 + 下划线词边界切分，`admin_price` / `min_level` 彻底告别子串误判。
  3. 多行结果按主键/实体名对齐比对，并对历史版本留档（如 V1.0/V1.1 vs 线上 V1.2）做版本区分防误报。

### 2. 数据库离线降级防幻觉与 Golden QA 越权直返（`engine/orchestration/`）
- **修复前**：
  1. `db_mcp` 离线时编排层虽降级为 `DOC_ONLY`，但降级原因未透传进最终 LLM Prompt，模型仍可能将过期文档数值当作线上实测口径输出。
  2. Golden QA 相似度 `>= 0.95` 时无条件短路直返，跨项目、跨数据版本或本应实时查库的问题可能被旧错题直接覆盖。
- **修复后**：
  1. 三层 Prompt 组装器在检测到 `db_degraded_reason` 时自动注入显式 `【数据源降级提示（数据库当前不可用）】`，并在 `chat_router` 自动将该次轨迹捕获至隔离待审池 `feedback_events.jsonl`。
  2. `golden_guard.py` 强制校验 `project_id` / `environment` / `data_version` 与问题版本标签，且在 `DB_ONLY` / `HYBRID` / 存在 DB 证据或 DB 降级时禁止跳过查库直返。

### 3. 跨项目 BM25 词典隔离（`engine/retrieval/rag_core/bm25_engine.py`）
- **修复前**：直接使用 `jieba` 进程级全局默认分词器并硬编码注入 66 个单一游戏专属词条，切换项目时词典互相污染且无法支持纯通用引擎分发。
- **修复后**：精准解冻改造 `bm25_engine.py` 为每个检索实例创建独立 `jieba.Tokenizer()` 并仅加载当前 `ProjectContext.glossary.domain_terms`；`rag_core/constants.py` 引擎默认词表清空为空元组，实现彻底的跨项目词法隔离。

---

## 五、目录结构速览

| 目录 / 文件 | 职责 |
| --- | --- |
| `engine/pack_loader/` | 只读 `ProjectContext` 加载器、密匙泄露校验、Schema 指纹与跨服务握手校验（零反向导入） |
| `engine/orchestration/` | Fast / Deep 双车道编排、三层 Prompt 组装、Pack 驱动统一路由、`citations` 与 `golden_guard` |
| `engine/conflict_checker/` | 标准证据模型 `EvidenceRecord`、量纲归一化与多行实体冲突检测 |
| `engine/retrieval/retrieval_mcp/` | 独立只读文档 MCP 服务（`:8790`，pgvector + 独立 `jieba.Tokenizer` BM25 + 黄金错题本） |
| `engine/db_mcp/` | 独立只读 MySQL MCP 服务（`:8791`，AST/白名单 SQL 守卫 + 统一 `ToolError` 契约） |
| `engine/ingestion/` | 后台增量文档清洗、父子切块与 pgvector 入库 Worker |
| `apps/workbench/` | FastAPI 门户（`:8800`）：两层鉴权、固化发布/回滚、隔离反馈池、原生模块化前端 `web/` |
| `packs/` | 项目适配包目录（`_template/`、`demo_starfield/`、`demo_doc_only/`） |
| `var/<project_id>/` | 按项目物理隔离的运行态目录（`draft/`、`releases/`、`active_release.json`、`feedback/`、`data_store/`） |
| `scripts/` | `bootstrap_pack.py`（只读幂等初始化）、`init_pgvector_hnsw.py`（动态 HNSW 索引 DDL）等运维工具 |
| `sql/` | PostgreSQL + pgvector 初始化 DDL（`001~005` 基础表 + `006_pgvector_hnsw_template.sql` 动态索引模板） |

---

## 六、开发验收命令

```powershell
# 安装模拟资料包静态验证依赖
.venv\Scripts\python.exe -m pip install -r packs/demo_starfield/requirements.txt -r packs/demo_starfield/requirements-docs.txt
# 全量单元测试 + 阶段 C 契约测试 + 阶段 D 12 项端到端验收
.venv\Scripts\python.exe -m pytest engine/pack_loader/tests engine/retrieval/retrieval_mcp/tests engine/db_mcp/tests engine/ingestion/tests apps/workbench/tests tests packs/demo_starfield/tests -q --ignore=apps/workbench/tests/test_pg_acceptance.py --ignore=tests/test_badcase_golden_loop_pg.py

# 只读 SQL 守卫专项验收
.venv\Scripts\python.exe packs/demo_starfield/scripts/check_sql_guard.py
```

当前完整开发工作区基线包含本地评测集。仅复制 Git 跟踪文件时，`engine/pack_loader/tests/test_pack_loader.py` 需要先创建 `packs/demo_doc_only/docs`；`apps/workbench/tests/test_eval_engine.py` 与 `apps/workbench/tests/test_feedback_and_routers.py` 中的两条旧测试还依赖被 Git 忽略的 `eval_dataset.jsonl`。公开分支发版前需将这些评测测试迁移为自包含模拟夹具。

PG Store 的内存模拟验收可执行 `.venv\Scripts\python.exe -m pytest apps/workbench/tests/test_pg_acceptance.py -q`。完成独立测试库的 PostgreSQL/pgvector 初始化后，使用 `.venv\Scripts\python.exe -m pytest tests/test_badcase_golden_loop_pg.py -q` 验证真实 Badcase → Golden QA 闭环（测试会准备独立的测试数据库）。
