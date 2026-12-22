"""LocalParentStore 单元测试（加载、mtime 热刷新、强制重载与异常处理）。"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from engine.retrieval.retrieval_mcp.exceptions import StoreIOError
from engine.retrieval.retrieval_mcp.parent_store import LocalParentStore
from engine.retrieval.retrieval_mcp.tests.conftest import FakeEmbedModel, FakeRegistry, make_sample_parents, write_parents_file


def test_parent_store_loads_and_reads_doc_hash(tmp_parents_path: Path) -> None:
    registry = FakeRegistry(FakeEmbedModel())
    store = LocalParentStore(parents_path=tmp_parents_path, registry=registry)

    parents = store.get_all_parents()
    assert "planet_dev.md#DOC" in parents
    assert store.get_doc_hash("planet_dev.md") == "hash_a_v1"
    assert store.get_doc_hash("arena_rules.md") == "hash_b_v1"
    assert store.get_doc_hash("missing.md") is None
    assert registry.invalidate_count == 1


def test_parent_store_auto_reloads_on_mtime_change(tmp_parents_path: Path) -> None:
    registry = FakeRegistry(FakeEmbedModel())
    store = LocalParentStore(parents_path=tmp_parents_path, registry=registry)
    assert store.get_doc_hash("planet_dev.md") == "hash_a_v1"
    initial_mtime = os.path.getmtime(tmp_parents_path)

    updated = make_sample_parents(hash_a="hash_a_v2", hash_b="hash_b_v1")
    write_parents_file(tmp_parents_path, updated, bump_mtime=initial_mtime + 5.0)

    assert store.get_doc_hash("planet_dev.md") == "hash_a_v2"
    assert registry.invalidate_count == 2


def test_parent_store_explicit_reload(tmp_parents_path: Path) -> None:
    registry = FakeRegistry(FakeEmbedModel())
    store = LocalParentStore(parents_path=tmp_parents_path, registry=registry)
    store.get_all_parents()
    store.reload()
    assert registry.invalidate_count == 2


def test_parent_store_raises_on_missing_or_invalid_file(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.json"
    store = LocalParentStore(parents_path=missing)
    with pytest.raises(StoreIOError):
        store.get_all_parents()

    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2, 3]", encoding="utf-8")
    bad_store = LocalParentStore(parents_path=bad)
    with pytest.raises(StoreIOError):
        bad_store.get_all_parents()
