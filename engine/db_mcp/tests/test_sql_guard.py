"""SQLReadOnlyGuard AST 只读安全守卫与旁路攻击向量测试。"""
from __future__ import annotations

import pytest

from engine.db_mcp.exceptions import BlockedSchemaError, SQLGuardViolationError
from engine.db_mcp.schemas import SQLStatementKind
from engine.db_mcp.sql_guard import SQLReadOnlyGuard


@pytest.fixture
def guard() -> SQLReadOnlyGuard:
    return SQLReadOnlyGuard(
        max_rows=50,
        allowed_databases=("game_db",),
        default_database="game_db",
    )


@pytest.mark.parametrize(
    ("sql", "expected_kind", "expected_limit", "expected_capped"),
    [
        ("SELECT * FROM player_items", SQLStatementKind.SELECT, 50, False),
        ("SELECT * FROM game_db.player_items", SQLStatementKind.SELECT, 50, False),
        ("SELECT id, item_name FROM player_items LIMIT 10", SQLStatementKind.SELECT, 10, False),
        ("SELECT id FROM player_items LIMIT 200", SQLStatementKind.SELECT, 50, True),
        ("SELECT 1 UNION SELECT 2", SQLStatementKind.SELECT, 50, False),
        ("WITH cte AS (SELECT id FROM player_items) SELECT * FROM cte", SQLStatementKind.SELECT, 50, False),
        ("SHOW TABLES", SQLStatementKind.SHOW, None, False),
        ("SHOW CREATE TABLE player_items", SQLStatementKind.SHOW, None, False),
        ("SHOW FIELDS FROM player_items", SQLStatementKind.SHOW, None, False),
        ("DESCRIBE player_items", SQLStatementKind.DESCRIBE, None, False),
        ("DESC player_items", SQLStatementKind.DESCRIBE, None, False),
        ("EXPLAIN SELECT * FROM player_items", SQLStatementKind.EXPLAIN, None, False),
    ],
)
def test_allows_readonly_queries_and_caps_limit(
    guard: SQLReadOnlyGuard,
    sql: str,
    expected_kind: SQLStatementKind,
    expected_limit: int | None,
    expected_capped: bool,
) -> None:
    res = guard.validate_and_rewrite(sql)
    assert res.statement_kind == expected_kind
    assert res.applied_limit == expected_limit
    assert res.limit_capped is expected_capped
    if expected_limit is not None:
        assert f"LIMIT {expected_limit}" in res.guarded_sql.upper()


@pytest.mark.parametrize(
    "bad_sql",
    [
        "",
        "   ",
        ";",
        "SELECT 1; DROP TABLE player_items",
        "SELECT 1; SELECT 2",
        "SELECT 1;;",
        "NOT VALID SQL ((",
        "INSERT INTO player_items (id) VALUES (1)",
        "UPDATE player_items SET item_name = 'x' WHERE id = 1",
        "DELETE FROM player_items WHERE id = 1",
        "CREATE TABLE evil (id INT)",
        "DROP TABLE player_items",
        "ALTER TABLE player_items ADD COLUMN x INT",
        "TRUNCATE TABLE player_items",
        "REPLACE INTO player_items VALUES (1, 2, 'x')",
        "MERGE INTO a USING b ON a.id = b.id WHEN MATCHED THEN DELETE",
        "GRANT ALL ON *.* TO 'evil'@'%'",
        "REVOKE ALL ON *.* FROM 'root'@'localhost'",
        "LOCK TABLES player_items WRITE",
        "CALL dangerous_proc()",
        "SET GLOBAL max_execution_time = 0",
        "USE game_db",
        "USE other_db",
        "SELECT * FROM other_db.player_items",
        "WITH cte AS (DELETE FROM player_items RETURNING *) SELECT * FROM cte",
        "SELECT * INTO OUTFILE '/tmp/dump.txt' FROM player_items",
        "SELECT * FROM player_items INTO DUMPFILE '/tmp/dump.bin'",
        "SELECT id INTO @myvar FROM player_items",
        "SELECT * FROM player_items FOR UPDATE",
        "SELECT * FROM player_items LOCK IN SHARE MODE",
        "SELECT SLEEP(5)",
        "SELECT BENCHMARK(1000000, MD5('a'))",
        "SELECT GET_LOCK('lock1', 5)",
        "SELECT LOAD_FILE('/etc/passwd')",
        "SELECT * FROM player_items WHERE SLEEP(1) = 0",
        "EXPLAIN SELECT SLEEP(1)",
        "SELECT /*!50000 1 */",
        "SELECT /*!50000 DROP TABLE player_items */ 1",
        "SELECT /*+ SET_VAR(max_execution_time=999999) */ 1",
        "EXPLAIN ANALYZE SELECT * FROM player_items",
        "EXPLAIN DELETE FROM player_items",
        "EXPLAIN INSERT INTO player_items VALUES (1)",
        "SHOW GRANTS",
        "SHOW DATABASES",
    ],
)
def test_rejects_unsafe_sql_and_bypass_vectors(guard: SQLReadOnlyGuard, bad_sql: str) -> None:
    with pytest.raises(SQLGuardViolationError):
        guard.validate_and_rewrite(bad_sql)


@pytest.mark.parametrize(
    "blocked_sql",
    [
        "SELECT * FROM mysql.user",
        "SELECT * FROM sys.schema_table_statistics",
        "SELECT * FROM performance_schema.threads",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM (SELECT * FROM mysql.db) t",
        "SHOW TABLES FROM mysql",
        "DESCRIBE mysql.user",
        "EXPLAIN SELECT * FROM performance_schema.events_statements_current",
    ],
)
def test_rejects_blocked_system_schemas(guard: SQLReadOnlyGuard, blocked_sql: str) -> None:
    with pytest.raises(BlockedSchemaError):
        guard.validate_and_rewrite(blocked_sql)
