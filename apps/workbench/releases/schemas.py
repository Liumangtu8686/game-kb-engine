"""固化发布快照、草稿与回滚指针强类型契约（严禁包含密钥）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

_SECRET_KEY_FRAGMENTS = ("api_key", "secret", "password", "token", "dsn", "authorization")


def contains_secret_key(data: Any) -> bool:
    """递归检查任意嵌套字典是否误夹带密钥字段名。"""
    if isinstance(data, dict):
        for key, value in data.items():
            low = str(key).lower()
            if any(frag in low for frag in _SECRET_KEY_FRAGMENTS):
                return True
            if contains_secret_key(value):
                return True
    elif isinstance(data, list):
        return any(contains_secret_key(item) for item in data)
    return False


class QueryTimeParams(BaseModel):
    """查询期参数（随 active_release.json 即时生效，无需重建索引）。"""

    top_k: int = Field(default=5, ge=1, le=50)
    min_score: float = Field(default=0.03, ge=0.0, le=1.0)
    refusal_top1_threshold: float = Field(default=0.30, ge=0.0, le=1.0)
    rerank_min_score: float = Field(default=0.35, ge=0.0, le=1.0)
    enable_dense: bool = True
    dense_top_n: int = Field(default=15, ge=1, le=100)
    enable_bm25: bool = True
    bm25_top_n: int = Field(default=20, ge=1, le=100)
    bm25_k1: float = Field(default=1.5, ge=0.1, le=5.0)
    bm25_b: float = Field(default=0.75, ge=0.0, le=1.0)
    enable_rrf: bool = True
    rrf_k: int = Field(default=60, ge=1, le=500)
    dense_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    bm25_weight: float = Field(default=1.0, ge=0.0, le=10.0)
    enable_rerank: bool = True
    rerank_mode: Literal["local", "api", "off"] = "api"
    rerank_model: str = "BAAI/bge-reranker-v2-m3"
    rerank_top_n: int = Field(default=15, ge=1, le=100)
    expand: Literal["auto", "none", "section", "chapter", "doc"] = "auto"
    budget: int = Field(default=8000, ge=500, le=64000)
    golden_qa_direct_return_enabled: bool = True
    golden_qa_direct_return_threshold: float = Field(default=0.95, ge=0.0, le=1.0)


class IngestionTimeParams(BaseModel):
    """入库期参数（变更后必须重建索引并提升 kb_revision 后才允许发布）。"""

    embedding_model: str = "BAAI/bge-m3"
    embedding_dim: int = Field(default=1024, ge=64, le=8192)
    prod_namespace: str = "prod"
    chunk_target_chars: int = Field(default=500, ge=100, le=4000)
    chunk_max_chars: int = Field(default=800, ge=200, le=8000)
    chunk_min_chars: int = Field(default=250, ge=50, le=2000)
    tail_merge_chars: int = Field(default=120, ge=0, le=1000)


class DraftConfigState(BaseModel):
    """var/<project_id>/draft/draft_config.json 持久化草稿态。"""

    project_id: str
    query_params: QueryTimeParams = Field(default_factory=QueryTimeParams)
    ingestion_params: IngestionTimeParams = Field(default_factory=IngestionTimeParams)
    kb_revision: int = Field(default=0, ge=0)
    baseline_eval_run_id: str = ""
    candidate_eval_run_id: str = ""
    eval_comparison: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""
    requires_reindex: bool = False
    updated_by: str = ""
    updated_at: datetime


class DraftUpdateRequest(BaseModel):
    """PUT /api/admin/releases/draft 请求体。"""

    query_params: QueryTimeParams | None = None
    ingestion_params: IngestionTimeParams | None = None
    kb_revision: int | None = Field(default=None, ge=0)
    baseline_eval_run_id: str | None = None
    candidate_eval_run_id: str | None = None
    eval_comparison: dict[str, Any] | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _reject_secrets(self) -> DraftUpdateRequest:
        if self.eval_comparison and contains_secret_key(self.eval_comparison):
            raise ValueError("eval_comparison 严禁包含密钥或令牌字段")
        return self


class ReleaseSnapshot(BaseModel):
    """var/<project_id>/releases/<release_id>/release.json 不可变发布快照（零密钥）。"""

    release_id: str
    project_id: str
    pack_version: str = ""
    pack_hash: str = ""
    prompt_hash: str = ""
    schema_fingerprint: str = ""
    kb_revision: int = 0
    environment: str = ""
    data_version: str = ""
    query_params: QueryTimeParams = Field(default_factory=QueryTimeParams)
    ingestion_params: IngestionTimeParams = Field(default_factory=IngestionTimeParams)
    baseline_eval_run_id: str = ""
    candidate_eval_run_id: str = ""
    eval_comparison: dict[str, Any] = Field(default_factory=dict)
    notes: str = ""
    created_by: str = ""
    created_at: datetime


class ActiveReleasePointer(BaseModel):
    """var/<project_id>/active_release.json 线上只读生效指针。"""

    project_id: str
    active_release_id: str
    pack_version: str = ""
    pack_hash: str = ""
    prompt_hash: str = ""
    schema_fingerprint: str = ""
    kb_revision: int = 0
    environment: str = ""
    data_version: str = ""
    activated_at: datetime
    activated_by: str = ""
    previous_release_id: str = ""


class ReleasePublishRequest(BaseModel):
    """POST /api/admin/releases/publish 请求体。"""

    release_id: str = Field(default="", max_length=64)
    kb_revision: int | None = Field(default=None, ge=0)
    notes: str = ""
    activate: bool = True
    eval_comparison: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _reject_secrets(self) -> ReleasePublishRequest:
        if self.eval_comparison and contains_secret_key(self.eval_comparison):
            raise ValueError("eval_comparison 严禁包含密钥或令牌字段")
        return self


class ReleaseListResponse(BaseModel):
    """GET /api/admin/releases 响应。"""

    project_id: str
    active_release_id: str = ""
    items: list[ReleaseSnapshot] = Field(default_factory=list)


class ChatReleaseIdentityResponse(BaseModel):
    """GET /api/chat/release 普通问答端只读身份与生效发布信息（零密钥）。"""

    project_id: str
    display_name: str = ""
    pack_version: str = ""
    pack_hash: str = ""
    environment: str = ""
    data_version: str = ""
    db_enabled: bool = False
    active_release: ActiveReleasePointer | None = None
