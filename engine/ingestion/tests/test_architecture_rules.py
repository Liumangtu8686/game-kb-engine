"""ingestion 工程规范红线自检（文件行数、函数行数、嵌套深度、print 禁用、隔离红线、DDL 检查）。"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
INGESTION_DIR = ROOT_DIR / "engine" / "ingestion"
SQL_FILE = ROOT_DIR / "sql" / "002_ingestion_pg.sql"

MAX_FILE_LINES = 500
MAX_FUNC_LINES = 60
MAX_NESTING_DEPTH = 3
FORBIDDEN_IMPORTS = {"retrieval_mcp", "llm_app", "rag_core", "apps", "chunker", "cleaner", "indexer", "search"}
FORBIDDEN_IMPORT_PREFIXES = (
    "engine.retrieval",
    "engine.orchestration",
    "engine.conflict_checker",
    "engine.eval",
    "engine.db_mcp",
    "apps.workbench",
)
CONTROL_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.With,
    ast.AsyncWith,
    ast.Try,
    ast.Match,
)


def _iter_all_py_files() -> list[Path]:
    return [p for p in sorted(INGESTION_DIR.rglob("*.py")) if "__pycache__" not in p.parts]


def _max_nesting_depth(node: ast.AST, depth: int = 0) -> int:
    best = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        next_depth = depth + (1 if isinstance(child, CONTROL_NODES) else 0)
        best = max(best, _max_nesting_depth(child, next_depth))
    return best


def _check_func_node(py_file: Path, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
    func_len = (node.end_lineno or node.lineno) - node.lineno + 1
    assert func_len <= MAX_FUNC_LINES, f"{py_file.name}:{node.name} has {func_len} lines"
    depth = _max_nesting_depth(node)
    assert depth <= MAX_NESTING_DEPTH, f"{py_file.name}:{node.name} nesting {depth} > {MAX_NESTING_DEPTH}"


def _check_prod_node(py_file: Path, node: ast.AST) -> None:
    if isinstance(node, ast.Import):
        for alias in node.names:
            assert alias.name.split(".")[0] not in FORBIDDEN_IMPORTS
            assert not alias.name.startswith(FORBIDDEN_IMPORT_PREFIXES)
    if isinstance(node, ast.ImportFrom) and node.module:
        assert node.module.split(".")[0] not in FORBIDDEN_IMPORTS
        assert not node.module.startswith(FORBIDDEN_IMPORT_PREFIXES)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
        raise AssertionError(f"forbidden print() call in {py_file}:{node.lineno}")


def _check_single_py_file(py_file: Path, is_prod: bool) -> None:
    text = py_file.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert len(lines) <= MAX_FILE_LINES, f"{py_file} exceeds {MAX_FILE_LINES} lines ({len(lines)})"

    tree = ast.parse(text, filename=str(py_file))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _check_func_node(py_file, node)
        if is_prod:
            _check_prod_node(py_file, node)


def test_sql_migration_002_contract() -> None:
    sql_text = SQL_FILE.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS chunk_mappings" in sql_text
    assert "CREATE TABLE IF NOT EXISTS ingestion_runs" in sql_text
    assert "REFERENCES parent_chunks(parent_id) ON DELETE CASCADE" in sql_text
    assert "REFERENCES documents(doc_id) ON DELETE CASCADE" in sql_text
    assert "INSERT INTO schema_migrations" in sql_text
    assert "'002_ingestion_pg'" in sql_text
    assert "ON CONFLICT (version) DO NOTHING" in sql_text


def test_python_size_nesting_isolation_and_no_print() -> None:
    for py_file in _iter_all_py_files():
        is_prod = "tests" not in py_file.parts
        _check_single_py_file(py_file, is_prod=is_prod)
