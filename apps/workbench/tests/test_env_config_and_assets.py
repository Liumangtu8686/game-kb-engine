"""测试 .env 脱敏读取/写入服务与文档图片资源安全路由。"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from engine.config import LLMAppSettings, LLMProvider
from apps.workbench.env_config_service import EnvConfigService, EnvConfigUpdateRequest
from apps.workbench.main import create_app
from apps.workbench.tests.test_app_smoke import _SmokeLLMClient, _SmokeMCPClient
from engine.llm.factory import LLMClientFactory
from engine.mcp_client.registry import MCPRegistry


def test_env_config_service_masks_keys_and_updates_dotenv(tmp_path: Path, monkeypatch) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nSILICONFLOW_API_KEY=sk-keep-me\nOPENAI_API_KEY=sk-openai-123456\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DEFAULT_LLM_PROVIDER", raising=False)
    settings = LLMAppSettings(
        _env_file=None,
        DEEPSEEK_API_KEY="",
        OPENAI_API_KEY="sk-openai-123456",
        OPENAI_BASE_URL="https://api.siliconflow.cn/v1",
        OPENAI_DEFAULT_MODEL="deepseek-ai/DeepSeek-V3",
        DOC_ASSETS_BASE_URL="http://192.168.1.50:9000/docs/",
    )
    svc = EnvConfigService(settings=settings, env_path=env_file)

    initial = svc.get_config()
    assert initial.default_provider == LLMProvider.OPENAI
    assert initial.doc_assets_base_url == "http://192.168.1.50:9000/docs"
    assert initial.providers["openai"].has_api_key is True
    assert initial.providers["openai"].api_key_masked == "sk-****3456"
    assert "sk-openai-123456" not in initial.model_dump_json()

    updated = svc.update_config(
        EnvConfigUpdateRequest(
            provider=LLMProvider.OPENAI,
            model="Qwen/Qwen2.5-72B-Instruct",
            base_url="https://api.siliconflow.cn/v1",
            api_key="",
        )
    )
    assert updated.providers["openai"].model == "Qwen/Qwen2.5-72B-Instruct"
    assert updated.providers["openai"].has_api_key is True
    written = env_file.read_text(encoding="utf-8")
    assert "# comment" in written
    assert "SILICONFLOW_API_KEY=sk-keep-me" in written
    assert "OPENAI_DEFAULT_MODEL=Qwen/Qwen2.5-72B-Instruct" in written


def test_doc_assets_endpoint_serves_configured_dir_and_blocks_traversal(tmp_path: Path) -> None:
    asset_root = tmp_path / "custom_assets"
    img_dir = asset_root / "SF_A01_星港补给包" / "images"
    img_dir.mkdir(parents=True)
    (img_dir / "img-01.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    settings = LLMAppSettings(
        _env_file=None,
        DEEPSEEK_API_KEY="sk-smoke",
        DOC_ASSETS_DIRS=str(asset_root),
        eval_e2e_runs_dir=tmp_path / "runs",
        badcases_path=tmp_path / "badcases.jsonl",
    )
    app = create_app(
        settings=settings,
        mcp_registry=MCPRegistry(clients={"doc_mcp": _SmokeMCPClient()}),
        llm_factory=LLMClientFactory(settings, clients={LLMProvider.DEEPSEEK: _SmokeLLMClient()}),
    )
    with TestClient(app) as client:
        ok = client.get(
            "/api/doc-assets",
            params={"doc_id": "SF_A01_星港补给包.md", "path": "images/img-01.png"},
        )
        assert ok.status_code == 200
        assert ok.headers["content-type"].startswith("image/")

        traversal = client.get(
            "/api/doc-assets",
            params={"doc_id": "SF_A01_星港补给包.md", "path": "../../.env"},
        )
        assert traversal.status_code == 400
