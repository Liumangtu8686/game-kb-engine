"""Workbench 单测公共夹具：显式隔离本机 .env 中的 STORAGE_BACKEND 与 PROJECT_PACK。"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_workbench_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("PROJECT_PACK", "")
    monkeypatch.setenv("WORKBENCH_ALLOW_INSECURE_LOCAL_DEV", "true")
