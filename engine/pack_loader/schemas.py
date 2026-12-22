"""Project Pack 只读强类型契约模型（仅依赖标准库与 Pydantic v2）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class UnitSpec(_FrozenModel):
    """单个业务量纲/单位换算规则。"""

    symbol: str
    canonical: str
    factor: float = Field(gt=0.0)


class PackManifest(_FrozenModel):
    """manifest.yaml：Pack 身份标识、版本与开关声明。"""

    project_id: str = Field(min_length=2, max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    pack_version: str = Field(default="0.1.0", min_length=1, max_length=32)
    schema_version: str = Field(default="1.0", min_length=1, max_length=16)
    environment: str = Field(default="dev", min_length=1, max_length=32)
    db_enabled: bool = False
    data_version: str = Field(default="", max_length=64)
    description: str = Field(default="", max_length=512)


class ProjectProfile(_FrozenModel):
    """project.yaml：游戏业务画像、货币、单位与路径约定（严禁包含密钥）。"""

    game_name: str = Field(min_length=1, max_length=128)
    genre: str = Field(default="generic", max_length=64)
    language: str = Field(default="zh-CN", max_length=16)
    currencies: tuple[str, ...] = ()
    unit_conventions: dict[str, UnitSpec] = Field(default_factory=dict)
    doc_source_dir: str = Field(default="docs", max_length=256)
    eval_dataset_path: str = Field(default="", max_length=256)
    table_manifest_path: str = Field(default="", max_length=256)
    prompt_context: str = Field(default="", max_length=4000)
    anaphora_markers: tuple[str, ...] = ()


class RoutingConfig(_FrozenModel):
    """routing.yaml：表名/配置 ID 识别、数值与路由触发词配置。"""

    table_name_pattern: str = Field(default="", max_length=512)
    config_id_pattern: str = Field(default="", max_length=512)
    table_prefixes: tuple[str, ...] = ()
    pk_columns: tuple[str, ...] = ("id",)
    numeric_keywords: tuple[str, ...] = ()
    db_trigger_keywords: tuple[str, ...] = ()
    doc_only_keywords: tuple[str, ...] = ()


class EvidencePolicy(_FrozenModel):
    """evidence_policy.yaml：多源权威口径、冲突容差、单位缩放与拒答策略。"""

    source_priority: tuple[Literal["db", "doc", "golden_qa"], ...] = ("db", "doc", "golden_qa")
    db_authority_note: str = Field(
        default="涉及当前线上配置数值、限购、冷却与开关状态时，以只读数据库当前记录为准。",
        max_length=1000,
    )
    doc_authority_note: str = Field(
        default="策划文档负责解释玩法机制、规则逻辑与历史设计背景。",
        max_length=1000,
    )
    conflict_tolerance: float = Field(default=1e-6, ge=0.0)
    unit_scales: dict[str, UnitSpec] = Field(default_factory=dict)
    currency_symbols: tuple[str, ...] = ()
    refusal_phrases_strong: tuple[str, ...] = ()
    refusal_phrases_weak: tuple[str, ...] = ()
    golden_qa_require_scope_match: bool = True


class RetrievalPackConfig(_FrozenModel):
    """retrieval.yaml：嵌入模型、维度、精排、阈值与命名空间绑定。"""

    embedding_model: str = Field(default="BAAI/bge-m3", min_length=1, max_length=128)
    embedding_dim: int = Field(default=1024, ge=64, le=8192)
    rerank_model: str = Field(default="BAAI/bge-reranker-v2-m3", max_length=128)
    rerank_mode: Literal["local", "api", "off"] = "api"
    top_k: int = Field(default=5, ge=1, le=50)
    refusal_top1_threshold: float = Field(default=0.30, ge=0.0, le=1.0)
    rerank_min_score: float = Field(default=0.03, ge=0.0, le=1.0)
    golden_qa_min_score: float = Field(default=0.85, ge=0.0, le=1.0)
    golden_qa_direct_return_threshold: float = Field(default=0.95, ge=0.0, le=1.0)
    prod_namespace: str = Field(default="prod", min_length=1, max_length=64)
    advisory_lock_seed: str = Field(default="", max_length=64)


class GlossaryConfig(_FrozenModel):
    """glossary.yaml：项目专有术语词典与同义词别名表。"""

    domain_terms: tuple[str, ...] = ()
    aliases: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    entity_types: tuple[str, ...] = ()


class TableColumnSummary(_FrozenModel):
    """精简列元数据摘要。"""

    name: str
    data_type: str = ""
    comment: str = ""
    unit: str = ""


class TableSummary(_FrozenModel):
    """精简表元数据摘要。"""

    name: str
    comment: str = ""
    domain: str = ""
    pk_columns: tuple[str, ...] = ()
    columns: tuple[TableColumnSummary, ...] = ()


class TableManifestSummary(_FrozenModel):
    """TABLE_MANIFEST.json 解析后的只读 Schema 摘要。"""

    database: str = ""
    table_count: int = 0
    tables: tuple[TableSummary, ...] = ()
    schema_fingerprint: str = ""


class RuntimePaths(_FrozenModel):
    """按 project_id 隔离在 var/<project_id>/ 下的运行态路径集合。"""

    root: Path
    data_store: Path
    eval_e2e_runs: Path
    badcases_path: Path
    workbench_state_path: Path
    eval_experiments_path: Path
    sandbox_jobs_path: Path
    team_memory_path: Path
    sql_examples_path: Path
    knowledge_gaps_path: Path
    golden_qa_path: Path
    retrieval_config_path: Path
    parents_path: Path
    feedback_dir: Path
    draft_dir: Path
    releases_dir: Path
    active_release_path: Path


class ProjectContext(_FrozenModel):
    """跨服务共享的不可变只读项目上下文。"""

    pack_dir: Path
    manifest: PackManifest
    project: ProjectProfile
    routing: RoutingConfig
    evidence_policy: EvidencePolicy
    retrieval: RetrievalPackConfig
    glossary: GlossaryConfig
    table_manifest: TableManifestSummary = Field(default_factory=TableManifestSummary)
    pack_hash: str
    schema_fingerprint: str = ""
    advisory_lock_id: int
    runtime_paths: RuntimePaths

    @property
    def project_id(self) -> str:
        return self.manifest.project_id

    @property
    def db_enabled(self) -> bool:
        return self.manifest.db_enabled

    def resolve_doc_source_dir(self) -> Path:
        raw = Path(self.project.doc_source_dir)
        return raw if raw.is_absolute() else (self.pack_dir / raw).resolve()

    def resolve_eval_dataset_path(self) -> Path | None:
        if not self.project.eval_dataset_path.strip():
            return None
        raw = Path(self.project.eval_dataset_path)
        return raw if raw.is_absolute() else (self.pack_dir / raw).resolve()

    def table_names(self) -> tuple[str, ...]:
        return tuple(t.name for t in self.table_manifest.tables)

    def to_health_identity(self) -> dict[str, Any]:
        return {
            "project_id": self.manifest.project_id,
            "pack_version": self.manifest.pack_version,
            "pack_hash": self.pack_hash,
            "environment": self.manifest.environment,
            "data_version": self.manifest.data_version,
            "db_enabled": self.manifest.db_enabled,
            "schema_fingerprint": self.schema_fingerprint,
        }
