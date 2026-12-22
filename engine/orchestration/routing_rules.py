"""Fast/Deep 共享的 Pack 驱动确定性路由规则引擎（消除 intent_router 与 query_planner 漂移）。"""
from __future__ import annotations

from dataclasses import dataclass, field
import re

from engine.config import QueryIntent
from engine.pack_loader import ProjectContext

_DEFAULT_TABLE_NAME_PATTERN = re.compile(
    r"\b(?:t|tb|tbl|cfg|sys|log|dim|fact|user|player|item|role|hero|guild|order|activity|gift|pack|shop)_[a-z0-9_]{2,}\b",
    re.IGNORECASE,
)
_DEFAULT_CONFIG_ID_PATTERN = re.compile(
    r"(?:(?:config|cfg|item|pack|gift|hero|skill|buff|activity|shop|goods|quest|task|npc|monster|map|level)_?id"
    r"|\bid|配置\s*id|道具\s*id|礼包\s*id|商品\s*id|编号)\s*[:=：]?\s*\d{2,}\b",
    re.IGNORECASE,
)

GENERIC_STRONG_DB_KEYWORDS: tuple[str, ...] = (
    "查库",
    "查数据库",
    "数据库",
    "数据表",
    "表结构",
    "表清单",
    "有哪些表",
    "所有表",
    "列出表",
    "查表",
    "查一下表",
    "建表",
    "字段类型",
    "表字段",
    "主键",
    "外键",
    "索引",
    "mysql",
    "sql",
    "information_schema",
    "show tables",
    "describe ",
    "select ",
    "库里",
    "表里",
    "线上库",
    "实际入库",
    "多少行",
    "多少条记录",
    "行数",
)

GENERIC_WEAK_DB_KEYWORDS: tuple[str, ...] = (
    "字段",
    "配置表",
    "记录",
    "统计",
    "总数",
    "前十",
    "top",
    "排名",
    "最新",
    "明细",
    "数据",
    "表格",
)

GENERIC_STRONG_DOC_KEYWORDS: tuple[str, ...] = (
    "策划文档",
    "设计文档",
    "需求文档",
    "策划案",
    "文档里",
    "文档中",
    "文档口径",
    "文档规定",
    "玩法规则",
    "机制说明",
    "数值公式",
    "案子",
    "对比",
    "是否一致",
)

GENERIC_NUMERIC_KEYWORDS: tuple[str, ...] = (
    "刷新间隔",
    "限购次数",
    "限购",
    "道具属性",
    "线上参数",
    "配置明细",
    "配置表",
    "具体数值",
    "参数明细",
    "价格",
    "冷却时间",
    "概率",
    "掉落",
)

GENERIC_ANAPHORA_MARKERS: tuple[str, ...] = (
    "它",
    "这个",
    "那个",
    "上述",
    "上面",
    "刚才",
    "前面",
    "该表",
    "该礼包",
    "该道具",
    "这些",
    "同上",
    "其",
)


@dataclass(frozen=True)
class RoutingSignals:
    """对单条查询提取的确定性路由信号。"""

    matched_tables: tuple[str, ...] = ()
    has_config_id: bool = False
    has_strong_db_kw: bool = False
    has_pack_db_trigger: bool = False
    has_weak_db_kw: bool = False
    has_strong_doc_kw: bool = False
    has_doc_only_kw: bool = False
    has_numeric_kw: bool = False
    matched_signals: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_l1_db_hit(self) -> bool:
        return bool(self.matched_tables or self.has_config_id or self.has_strong_db_kw or self.has_pack_db_trigger)


class PackRoutingMatcher:
    """结合 ProjectContext.routing + TABLE_MANIFEST.json 的统一确定性路由匹配器。"""

    def __init__(self, project_context: ProjectContext | None = None) -> None:
        self._ctx = project_context
        self._table_patterns = self._compile_table_patterns(project_context)
        self._config_id_patterns = self._compile_config_id_patterns(project_context)
        self._manifest_table_re = self._compile_manifest_tables(project_context)
        self._db_triggers = self._build_tuple(
            project_context.routing.db_trigger_keywords if project_context else ()
        )
        self._doc_only_kws = self._build_tuple(
            project_context.routing.doc_only_keywords if project_context else ()
        )
        self._numeric_kws = self._build_tuple(
            (project_context.routing.numeric_keywords if project_context else ()) or GENERIC_NUMERIC_KEYWORDS
        )
        self._anaphora = self._build_tuple(
            (*GENERIC_ANAPHORA_MARKERS, *(project_context.project.anaphora_markers if project_context else ()))
        )

    @property
    def db_enabled(self) -> bool:
        return True if self._ctx is None else self._ctx.db_enabled

    @property
    def anaphora_markers(self) -> tuple[str, ...]:
        return self._anaphora

    def needs_coreference(self, query: str, has_history: bool) -> bool:
        return has_history and any(marker in query for marker in self._anaphora)

    def extract_signals(self, query: str) -> RoutingSignals:
        lowered = query.lower()
        tables = self._find_tables(query)
        has_cfg_id = any(p.search(query) for p in self._config_id_patterns)
        has_strong_db = any(kw in lowered for kw in GENERIC_STRONG_DB_KEYWORDS)
        has_pack_db = any(kw in lowered for kw in self._db_triggers)
        has_weak_db = any(kw in lowered for kw in GENERIC_WEAK_DB_KEYWORDS)
        has_strong_doc = any(kw in lowered for kw in GENERIC_STRONG_DOC_KEYWORDS)
        has_doc_only = any(kw in lowered for kw in self._doc_only_kws)
        has_numeric = any(kw in lowered for kw in self._numeric_kws)

        signals: list[str] = []
        if tables:
            signals.append(f"table:{','.join(tables[:3])}")
        if has_cfg_id:
            signals.append("config_id")
        if has_strong_db:
            signals.append("strong_db_kw")
        if has_pack_db:
            signals.append("pack_db_trigger")
        if has_strong_doc:
            signals.append("strong_doc_kw")
        if has_doc_only:
            signals.append("pack_doc_only_kw")
        if has_numeric:
            signals.append("numeric_kw")

        return RoutingSignals(
            matched_tables=tables,
            has_config_id=has_cfg_id,
            has_strong_db_kw=has_strong_db,
            has_pack_db_trigger=has_pack_db,
            has_weak_db_kw=has_weak_db,
            has_strong_doc_kw=has_strong_doc,
            has_doc_only_kw=has_doc_only,
            has_numeric_kw=has_numeric,
            matched_signals=tuple(signals),
        )

    def classify_l1(self, query: str) -> tuple[QueryIntent | None, str, RoutingSignals]:
        """L1 确定性路由：返回 (route_or_None, reason, signals)。"""
        sig = self.extract_signals(query)
        if not self.db_enabled:
            return QueryIntent.DOC_ONLY, "当前项目为纯文档模式（db_enabled=false），固定走 doc_only", sig
        if not sig.is_l1_db_hit:
            return None, "", sig
        if sig.has_strong_doc_kw or (sig.has_doc_only_kw and not sig.matched_tables and not sig.has_config_id):
            return QueryIntent.HYBRID, "L1规则命中库表/配置ID/查库词且含文档口径对比需求", sig
        return QueryIntent.DB_ONLY, "L1规则命中显式表名/配置ID/查库指令，直通 db_mcp", sig

    def classify_fallback(self, query: str) -> tuple[QueryIntent, str, RoutingSignals]:
        """L3 异常或无 LLM 时的规则兜底分类。"""
        sig = self.extract_signals(query)
        if not self.db_enabled:
            return QueryIntent.DOC_ONLY, "当前项目为纯文档模式（db_enabled=false），固定走 doc_only", sig
        if sig.has_numeric_kw and not (sig.has_doc_only_kw and not sig.has_pack_db_trigger):
            return QueryIntent.HYBRID, "L3规划回退规则：命中数值/配置明细关键词，走 hybrid", sig
        return QueryIntent.DOC_ONLY, "L3规划回退规则：常规文档问答，走 doc_only", sig

    def _find_tables(self, query: str) -> tuple[str, ...]:
        found: list[str] = []
        if self._manifest_table_re is not None:
            for match in self._manifest_table_re.finditer(query):
                name = match.group(0)
                if name not in found:
                    found.append(name)
        for pattern in self._table_patterns:
            for match in pattern.finditer(query):
                name = match.group(0)
                if name not in found:
                    found.append(name)
        return tuple(found)

    @staticmethod
    def _build_tuple(items: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item.strip().lower() for item in items if item and item.strip()))

    @staticmethod
    def _compile_table_patterns(ctx: ProjectContext | None) -> tuple[re.Pattern[str], ...]:
        patterns: list[re.Pattern[str]] = []
        if ctx is not None and ctx.routing.table_name_pattern.strip():
            patterns.append(re.compile(ctx.routing.table_name_pattern.strip(), re.IGNORECASE))
        if ctx is not None and ctx.routing.table_prefixes:
            escaped = "|".join(re.escape(p) for p in ctx.routing.table_prefixes if p.strip())
            if escaped:
                patterns.append(re.compile(rf"\b(?:{escaped})[a-z0-9_]+\b", re.IGNORECASE))
        if not patterns:
            patterns.append(_DEFAULT_TABLE_NAME_PATTERN)
        return tuple(patterns)

    @staticmethod
    def _compile_config_id_patterns(ctx: ProjectContext | None) -> tuple[re.Pattern[str], ...]:
        patterns: list[re.Pattern[str]] = []
        if ctx is not None and ctx.routing.config_id_pattern.strip():
            patterns.append(re.compile(ctx.routing.config_id_pattern.strip(), re.IGNORECASE))
        if ctx is not None and ctx.routing.pk_columns:
            pks = "|".join(re.escape(c) for c in ctx.routing.pk_columns if c.strip())
            if pks:
                patterns.append(re.compile(rf"\b(?:{pks})\s*[:=：]?\s*\d+\b", re.IGNORECASE))
        patterns.append(_DEFAULT_CONFIG_ID_PATTERN)
        return tuple(patterns)

    @staticmethod
    def _compile_manifest_tables(ctx: ProjectContext | None) -> re.Pattern[str] | None:
        if ctx is None:
            return None
        names = sorted({n.strip() for n in ctx.table_names() if n and n.strip()}, key=len, reverse=True)
        if not names:
            return None
        escaped = "|".join(re.escape(n) for n in names)
        return re.compile(rf"(?<![A-Za-z0-9_])(?:{escaped})(?![A-Za-z0-9_])", re.IGNORECASE)
