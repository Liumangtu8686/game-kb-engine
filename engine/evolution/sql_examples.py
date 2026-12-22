"""查库范例本 SQL_EXAMPLES.yaml 存储与 Dynamic Few-shot 召回（优先本地 8795/v1/rerank，离线词汇回退）。"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
import threading
from typing import Any
import uuid

import httpx
import yaml

from engine.config import (
    DEFAULT_LOCAL_RERANK_MODEL,
    DEFAULT_LOCAL_RERANK_TIMEOUT_SEC,
    DEFAULT_LOCAL_RERANK_URL,
    DEFAULT_SQL_EXAMPLE_MIN_SCORE,
    DEFAULT_SQL_EXAMPLE_TOP_K,
)
from engine.evolution.schemas import SQLExampleCreateRequest, SQLExampleRecord
from engine.exceptions import LLMAppError
from engine.schemas import SQLExampleHitRef

logger = logging.getLogger(__name__)

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_READONLY_SQL_START_RE = re.compile(r"^(SELECT|WITH|SHOW|DESCRIBE|DESC|EXPLAIN)\b", re.IGNORECASE)
_FORBIDDEN_SQL_VERB_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|GRANT|REVOKE|MERGE|CALL)\b",
    re.IGNORECASE,
)
_LEADING_SQL_COMMENTS_RE = re.compile(r"^(?:\s*--[^\n]*\n|\s*/\*[\s\S]*?\*/\s*)+")
_ALNUM_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


def is_loopback_url(url: str) -> bool:
    """判断 URL 是否指向本机回环地址，防止本地调用误走系统代理。"""
    try:
        host = (httpx.URL(url).host or "").lower()
    except Exception:
        return False
    return host in _LOOPBACK_HOSTS


def validate_readonly_example_sql(sql: str) -> str:
    """校验收藏的 SQL 范例必须为只读查询语句，防止写入/DDL 语句入库。"""
    clean = (sql or "").strip()
    if not clean:
        raise LLMAppError("SQL 语句不能为空", code="invalid_sql_example", status_code=400)
    stripped = _LEADING_SQL_COMMENTS_RE.sub("", clean).strip().rstrip(";").strip()
    if ";" in stripped:
        raise LLMAppError("查库范例仅允许单条只读 SQL 语句", code="invalid_sql_example", status_code=400)
    if not _READONLY_SQL_START_RE.match(stripped) or _FORBIDDEN_SQL_VERB_RE.search(stripped):
        raise LLMAppError(
            "查库范例仅支持只读 SELECT/SHOW/DESCRIBE 查询语句，禁止写入或 DDL 操作",
            code="invalid_sql_example",
            status_code=400,
        )
    return clean


class BaseSQLExampleStore(ABC):
    """查库范例本抽象存储与检索接口。"""

    @abstractmethod
    def list_examples(self) -> list[SQLExampleRecord]:
        """列出全部已收藏查库范例（按创建时间倒序）。"""

    @abstractmethod
    def add_example(self, req: SQLExampleCreateRequest) -> SQLExampleRecord:
        """校验并新增一条查库范例。"""

    @abstractmethod
    def delete_example(self, example_id: str) -> bool:
        """按 ID 删除查库范例，不存在返回 False。"""

    @abstractmethod
    async def retrieve(
        self,
        query: str,
        top_k: int = DEFAULT_SQL_EXAMPLE_TOP_K,
        min_score: float = DEFAULT_SQL_EXAMPLE_MIN_SCORE,
    ) -> list[SQLExampleHitRef]:
        """根据问题召回 Top-K 最相关查库范例作为 Dynamic Few-shot。"""


class YamlSQLExampleStore(BaseSQLExampleStore):
    """基于 YAML 文件的查库范例存储 + 本地 Rerank（8795）检索器。"""

    def __init__(
        self,
        path: Path,
        rerank_url: str = DEFAULT_LOCAL_RERANK_URL,
        rerank_model: str = DEFAULT_LOCAL_RERANK_MODEL,
        rerank_timeout_sec: float = DEFAULT_LOCAL_RERANK_TIMEOUT_SEC,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._path = path
        self._rerank_url = rerank_url.strip()
        self._rerank_model = rerank_model.strip() or DEFAULT_LOCAL_RERANK_MODEL
        self._rerank_timeout = max(1.0, rerank_timeout_sec)
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=self._rerank_timeout,
            trust_env=not is_loopback_url(self._rerank_url),
        )
        self._lock = threading.Lock()

    async def close(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    def list_examples(self) -> list[SQLExampleRecord]:
        with self._lock:
            items = self._read_all()
        return sorted(items, key=lambda x: x.created_at, reverse=True)

    def add_example(self, req: SQLExampleCreateRequest) -> SQLExampleRecord:
        clean_sql = validate_readonly_example_sql(req.sql)
        clean_tables = [t.strip() for t in req.tables if t and t.strip()]
        record = SQLExampleRecord(
            id=f"sqlex_{uuid.uuid4().hex[:10]}",
            question=req.question.strip(),
            tables=clean_tables,
            sql=clean_sql,
            note=req.note.strip(),
            created_at=datetime.now(timezone.utc),
        )
        with self._lock:
            items = self._read_all()
            items.append(record)
            self._write_all(items)
        return record

    def delete_example(self, example_id: str) -> bool:
        with self._lock:
            items = self._read_all()
            kept = [item for item in items if item.id != example_id]
            if len(kept) == len(items):
                return False
            self._write_all(kept)
        return True

    async def retrieve(
        self,
        query: str,
        top_k: int = DEFAULT_SQL_EXAMPLE_TOP_K,
        min_score: float = DEFAULT_SQL_EXAMPLE_MIN_SCORE,
    ) -> list[SQLExampleHitRef]:
        """优先调用本地 8795/v1/rerank（trust_env=False）召回 Top-K，服务不可用时回退轻量词汇匹配。"""
        clean_q = (query or "").strip()
        if not clean_q:
            return []
        examples = self.list_examples()
        if not examples:
            return []

        limit = max(1, top_k)
        docs = [_format_example_doc(ex) for ex in examples]
        scored = await self._score_with_rerank(clean_q, docs, limit)
        mode = "rerank"
        if scored is None:
            scored = _score_with_lexical(clean_q, docs)
            mode = "lexical_fallback"

        hits: list[SQLExampleHitRef] = []
        for idx, score in sorted(scored, key=lambda pair: pair[1], reverse=True):
            if idx < 0 or idx >= len(examples) or score < min_score:
                continue
            ex = examples[idx]
            hits.append(
                SQLExampleHitRef(
                    id=ex.id,
                    question=ex.question,
                    tables=ex.tables,
                    sql=ex.sql,
                    note=ex.note,
                    score=round(float(score), 4),
                    retriever_mode=mode,
                )
            )
            if len(hits) >= limit:
                break
        return hits

    async def _score_with_rerank(
        self,
        query: str,
        docs: list[str],
        top_n: int,
    ) -> list[tuple[int, float]] | None:
        if not self._rerank_url:
            return None
        payload = {
            "model": self._rerank_model,
            "query": query,
            "documents": docs,
            "top_n": min(len(docs), top_n),
        }
        try:
            resp = await self._http.post(
                self._rerank_url,
                json=payload,
                timeout=self._rerank_timeout,
            )
            resp.raise_for_status()
            return _parse_rerank_scores(resp.json())
        except Exception as exc:
            logger.warning("Local rerank for SQL_EXAMPLES unavailable, using lexical fallback: %s", exc)
            return None

    def _read_all(self) -> list[SQLExampleRecord]:
        if not self._path.exists():
            return []
        raw = yaml.safe_load(self._path.read_text(encoding="utf-8")) or {}
        raw_items = raw.get("examples") if isinstance(raw, dict) else raw
        if not isinstance(raw_items, list):
            return []
        return [SQLExampleRecord.model_validate(item) for item in raw_items]

    def _write_all(self, items: list[SQLExampleRecord]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"examples": [item.model_dump(mode="json") for item in items]}
        tmp_path = self._path.with_suffix(".yaml.tmp")
        tmp_path.write_text(
            yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        os.replace(tmp_path, self._path)


def _format_example_doc(ex: SQLExampleRecord) -> str:
    tables_text = ", ".join(ex.tables) if ex.tables else "未指定"
    return f"问题: {ex.question}\n关联表: {tables_text}\n备注: {ex.note}\nSQL: {ex.sql}"


def _parse_rerank_scores(body: Any) -> list[tuple[int, float]] | None:
    rows = body.get("results") if isinstance(body, dict) else body
    if not isinstance(rows, list):
        return None
    pairs: list[tuple[int, float]] = []
    for row in rows:
        if not isinstance(row, dict) or "index" not in row:
            continue
        score = row.get("relevance_score")
        if score is None:
            score = row.get("score")
        if score is None:
            continue
        pairs.append((int(row["index"]), float(score)))
    return pairs or None


def _tokenize_mixed(text: str) -> set[str]:
    low = (text or "").lower()
    tokens = set(_ALNUM_TOKEN_RE.findall(low))
    for run in _CJK_RUN_RE.findall(low):
        if len(run) == 1:
            tokens.add(run)
            continue
        for i in range(len(run) - 1):
            tokens.add(run[i : i + 2])
    return tokens


def _score_with_lexical(query: str, docs: list[str]) -> list[tuple[int, float]]:
    q_tokens = _tokenize_mixed(query)
    if not q_tokens:
        return []
    pairs: list[tuple[int, float]] = []
    for idx, doc in enumerate(docs):
        d_tokens = _tokenize_mixed(doc)
        if not d_tokens:
            pairs.append((idx, 0.0))
            continue
        overlap = len(q_tokens & d_tokens)
        score = overlap / max(1, len(q_tokens))
        pairs.append((idx, score))
    return pairs
