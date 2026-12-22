"""基于 sqlglot AST 的严格只读 MySQL SQL 安全守卫。"""
from __future__ import annotations

import logging
import re
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from engine.db_mcp.config import DEFAULT_ALLOWED_DATABASES, DEFAULT_BLOCKED_SCHEMAS, DEFAULT_MAX_ROWS
from engine.db_mcp.exceptions import BlockedSchemaError, SQLGuardViolationError
from engine.db_mcp.interfaces import BaseSQLGuard
from engine.db_mcp.schemas import GuardedSQL, SQLStatementKind

logger = logging.getLogger(__name__)

_MYSQL_DIALECT = "mysql"
_CONDITIONAL_COMMENT_RE = re.compile(r"/\*!")
_OUTFILE_OR_DUMPFILE_RE = re.compile(r"\bINTO\s+(OUTFILE|DUMPFILE)\b", re.IGNORECASE)
_SAFE_SHOW_COMMAND_RE = re.compile(
    r"^(FIELDS|KEYS)\s+FROM\s+[A-Za-z0-9_`.]+(?:\s+(?:FROM|IN)\s+[A-Za-z0-9_`]+)?(?:\s+(?:LIKE|WHERE)\s+.+)?$",
    re.IGNORECASE,
)

_ALLOWED_SHOW_TARGETS: frozenset[str] = frozenset(
    {
        "TABLES",
        "FULL TABLES",
        "COLUMNS",
        "FULL COLUMNS",
        "CREATE TABLE",
        "CREATE VIEW",
        "INDEX",
        "INDEXES",
        "TABLE STATUS",
        "VARIABLES",
        "COLLATION",
        "CHARACTER SET",
        "CHARSET",
        "ENGINES",
        "STATUS",
        "WARNINGS",
        "ERRORS",
    }
)

_FORBIDDEN_FUNCTION_NAMES: frozenset[str] = frozenset(
    {
        "SLEEP",
        "BENCHMARK",
        "GET_LOCK",
        "RELEASE_LOCK",
        "RELEASE_ALL_LOCKS",
        "IS_FREE_LOCK",
        "IS_USED_LOCK",
        "LOAD_FILE",
        "MASTER_POS_WAIT",
        "SOURCE_POS_WAIT",
        "WAIT_FOR_EXECUTED_GTID_SET",
        "WAIT_UNTIL_SQL_THREAD_AFTER_GTIDS",
        "SET_VAR",
    }
)

_FORBIDDEN_NODE_NAMES: tuple[str, ...] = (
    "Insert",
    "Update",
    "Delete",
    "Create",
    "Drop",
    "Alter",
    "Truncate",
    "TruncateTable",
    "Replace",
    "Merge",
    "Grant",
    "Revoke",
    "Lock",
    "Call",
    "Set",
    "Use",
    "Into",
    "Hint",
    "Transaction",
    "Commit",
    "Rollback",
    "Analyze",
    "Kill",
)

_FORBIDDEN_NODE_TYPES: tuple[type[exp.Expression], ...] = tuple(
    node_cls
    for name in _FORBIDDEN_NODE_NAMES
    if (node_cls := getattr(exp, name, None)) is not None
)


def _extract_identifier_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, exp.Expression):
        return (value.name or str(value)).strip("`\"' ").lower()
    return str(value).strip("`\"' ").lower()


def _extract_func_names(node: exp.Func) -> set[str]:
    names: set[str] = set()
    sql_name = node.sql_name()
    if sql_name:
        names.add(sql_name.upper())
    if node.name:
        names.add(node.name.upper())
    if isinstance(node.this, str) and node.this:
        names.add(node.this.upper())
    return names


class SQLReadOnlyGuard(BaseSQLGuard):
    """使用 sqlglot 对 MySQL 查询进行 AST 级只读校验与 LIMIT 封顶。"""

    def __init__(
        self,
        max_rows: int = DEFAULT_MAX_ROWS,
        blocked_schemas: tuple[str, ...] = DEFAULT_BLOCKED_SCHEMAS,
        allowed_databases: tuple[str, ...] = DEFAULT_ALLOWED_DATABASES,
        default_database: str = "",
    ) -> None:
        self._max_rows = max(1, int(max_rows))
        self._blocked_schemas = frozenset(s.strip().lower() for s in blocked_schemas if s.strip())
        self._allowed_databases = frozenset(s.strip().lower() for s in allowed_databases if s.strip())
        self._default_database = default_database.strip().lower()
        if self._default_database and not self._allowed_databases:
            raise ValueError("allowed_databases is required when default_database is configured")
        if self._default_database and self._default_database not in self._allowed_databases:
            raise ValueError("default_database must be included in allowed_databases")

    def validate_and_rewrite(self, sql: str) -> GuardedSQL:
        """校验 SQL 严格只读，拒绝危险语法与系统表，并强制封顶 LIMIT。"""
        raw_sql = (sql or "").strip()
        self._pre_parse_check(raw_sql)
        root = self._parse_single_statement(raw_sql)
        kind = self._classify_and_validate_root(root)
        referenced_schemas = self._walk_and_validate_ast(root)
        if self._default_database:
            referenced_schemas.add(self._default_database)
        applied_limit, limit_capped = self._enforce_limit(root, kind)
        guarded_sql = root.sql(dialect=_MYSQL_DIALECT)
        self._post_parse_check(guarded_sql)
        return GuardedSQL(
            original_sql=raw_sql,
            guarded_sql=guarded_sql,
            statement_kind=kind,
            applied_limit=applied_limit,
            limit_capped=limit_capped,
            referenced_schemas=sorted(referenced_schemas),
        )

    def _pre_parse_check(self, raw_sql: str) -> None:
        if not raw_sql:
            raise SQLGuardViolationError("SQL 不能为空")
        if _CONDITIONAL_COMMENT_RE.search(raw_sql):
            raise SQLGuardViolationError("禁止使用 MySQL 条件注释 (/*!...*/)")
        if _OUTFILE_OR_DUMPFILE_RE.search(raw_sql):
            raise SQLGuardViolationError("禁止使用 INTO OUTFILE / INTO DUMPFILE")

    def _post_parse_check(self, guarded_sql: str) -> None:
        if _CONDITIONAL_COMMENT_RE.search(guarded_sql):
            raise SQLGuardViolationError("改写后的 SQL 含非法条件注释 (/*!...*/)")

    def _parse_single_statement(self, raw_sql: str) -> exp.Expression:
        try:
            parsed = sqlglot.parse(raw_sql, read=_MYSQL_DIALECT)
        except ParseError as exc:
            raise SQLGuardViolationError(f"SQL 解析失败，拒绝执行: {exc}") from exc

        if len(parsed) != 1 or parsed[0] is None:
            raise SQLGuardViolationError("仅允许执行单条 SQL 语句，禁止多语句或空语句")
        return parsed[0]

    def _classify_and_validate_root(self, root: exp.Expression) -> SQLStatementKind:
        if isinstance(root, (exp.Select, exp.Union, exp.Intersect, exp.Except, exp.Subquery)):
            self._validate_query_root(root)
            return SQLStatementKind.SELECT
        if isinstance(root, exp.Show):
            self._validate_show_root(root)
            return SQLStatementKind.SHOW
        if isinstance(root, exp.Describe):
            return self._validate_describe_root(root)
        if isinstance(root, exp.Command):
            self._validate_command_root(root)
            return SQLStatementKind.SHOW
        raise SQLGuardViolationError(f"不支持的顶层语句类型: {type(root).__name__}")

    def _validate_query_root(self, root: exp.Expression) -> None:
        inner = root.this if isinstance(root, exp.Subquery) else root
        if not isinstance(inner, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
            raise SQLGuardViolationError(f"仅允许只读 SELECT 查询，拒绝: {type(inner).__name__}")

    def _validate_show_root(self, root: exp.Show) -> None:
        target = (root.name or "").strip().upper()
        if target not in _ALLOWED_SHOW_TARGETS:
            raise SQLGuardViolationError(f"禁止执行的 SHOW 语句类型: {target or 'UNKNOWN'}")

    def _validate_describe_root(self, root: exp.Describe) -> SQLStatementKind:
        style = str(root.args.get("style") or "").strip().upper()
        if style == "ANALYZE":
            raise SQLGuardViolationError("禁止执行 EXPLAIN ANALYZE（会实际执行查询）")
        target = root.this
        if isinstance(target, exp.Table):
            return SQLStatementKind.DESCRIBE
        if isinstance(target, (exp.Select, exp.Union, exp.Subquery)):
            self._validate_query_root(target)
            return SQLStatementKind.EXPLAIN
        raise SQLGuardViolationError(
            f"DESCRIBE/EXPLAIN 仅允许作用于表或 SELECT 查询，拒绝: {type(target).__name__}"
        )

    def _validate_command_root(self, root: exp.Command) -> None:
        cmd_name = str(root.this or "").strip().upper()
        cmd_expr = str(root.expression or "").strip()
        if cmd_name != "SHOW" or not _SAFE_SHOW_COMMAND_RE.match(cmd_expr):
            raise SQLGuardViolationError(f"禁止执行未授权命令: {cmd_name}")
        if ";" in cmd_expr:
            raise SQLGuardViolationError("命令中禁止包含分号")
        for token in re.findall(r"[A-Za-z0-9_]+", cmd_expr):
            if token.lower() in self._blocked_schemas:
                raise BlockedSchemaError(token.lower())
        for schema_name in re.findall(r"(?:FROM|IN)\s+[`\"]?([A-Za-z0-9_]+)[`\"]?\s*\.", cmd_expr, re.IGNORECASE):
            self._check_allowed_schema(schema_name)

    def _walk_and_validate_ast(self, root: exp.Expression) -> set[str]:
        referenced_schemas: set[str] = set()
        for node in root.walk():
            self._check_node_comments(node)
            self._check_forbidden_node(node, is_root=(node is root))
            schema_name = self._extract_and_check_schema(node)
            if schema_name:
                referenced_schemas.add(schema_name)
        return referenced_schemas

    def _check_node_comments(self, node: exp.Expression) -> None:
        for comment in getattr(node, "comments", None) or []:
            if str(comment).lstrip().startswith("!"):
                raise SQLGuardViolationError("禁止在 SQL AST 中包含条件注释 (/*!...*/)")

    def _check_forbidden_node(self, node: exp.Expression, is_root: bool) -> None:
        if isinstance(node, _FORBIDDEN_NODE_TYPES):
            raise SQLGuardViolationError(f"检测到禁止的写操作/锁/控制节点: {type(node).__name__}")
        if isinstance(node, exp.Command) and not is_root:
            raise SQLGuardViolationError("嵌套语句中禁止使用 Command 节点")
        if isinstance(node, exp.Select) and node.args.get("locks"):
            raise SQLGuardViolationError("禁止使用加锁读子句 (FOR UPDATE / LOCK IN SHARE MODE)")
        if isinstance(node, exp.Func):
            hit = _extract_func_names(node) & _FORBIDDEN_FUNCTION_NAMES
            if hit:
                raise SQLGuardViolationError(f"禁止调用高风险内置函数: {sorted(hit)[0]}")

    def _extract_and_check_schema(self, node: exp.Expression) -> str:
        schema_name = ""
        if isinstance(node, (exp.Table, exp.Column)):
            schema_name = _extract_identifier_text(node.args.get("db"))
        elif isinstance(node, exp.Show):
            schema_name = _extract_identifier_text(node.args.get("db"))
        if schema_name and schema_name in self._blocked_schemas:
            raise BlockedSchemaError(schema_name)
        if schema_name:
            self._check_allowed_schema(schema_name)
        return schema_name

    def _check_allowed_schema(self, schema_name: str) -> None:
        normalized = schema_name.strip().lower()
        if normalized in self._blocked_schemas:
            raise BlockedSchemaError(normalized)
        if not self._allowed_databases:
            raise SQLGuardViolationError("数据库白名单未配置，拒绝执行带库名 SQL")
        if normalized not in self._allowed_databases:
            raise SQLGuardViolationError(f"数据库不在允许白名单中: {normalized}")

    def _enforce_limit(self, root: exp.Expression, kind: SQLStatementKind) -> tuple[int | None, bool]:
        if kind != SQLStatementKind.SELECT:
            return None, False
        existing = root.args.get("limit")
        if existing is None:
            root.set("limit", exp.Limit(expression=exp.Literal.number(self._max_rows)))
            return self._max_rows, False

        limit_val = self._parse_limit_int(existing)
        if limit_val is None or limit_val < 0 or limit_val > self._max_rows:
            root.set("limit", exp.Limit(expression=exp.Literal.number(self._max_rows)))
            return self._max_rows, True
        return limit_val, False

    def _parse_limit_int(self, limit_node: exp.Limit) -> int | None:
        expr = limit_node.expression
        if isinstance(expr, exp.Literal) and not expr.is_string:
            try:
                return int(expr.this)
            except (TypeError, ValueError):
                return None
        return None
