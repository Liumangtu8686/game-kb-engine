"""RestrictedDocumentReviewAgent 单元测试（Task A 图注补丁 + Task B 只读审查 + 禁止改写正文）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from engine.ingestion.chunker import MarkdownDocChunker
from engine.ingestion.config import UI_SCREENSHOT_EXAMPLE_NOTICE, IngestionSettings
from engine.ingestion.review_agent import RestrictedDocumentReviewAgent


def test_review_agent_task_a_patches_only_captions_and_never_rewrites_body(tmp_path: Path) -> None:
    img_dir = tmp_path / "images"
    img_dir.mkdir()
    (img_dir / "ui_panel.png").write_bytes(b"fake-png-bytes")
    (img_dir / "flow.png").write_bytes(b"fake-flow-bytes")

    raw_md = (
        "# 商店系统\n\n"
        "## 限购规则\n"
        "每日限购 3 次，单价 100 钻石。\n\n"
        "![商店示意图](images/ui_panel.png)\n\n"
        "> 图示说明（界面示意图，图中数值为示例）：待看图补充——ui_panel.png\n\n"
        "## 购买流程图\n"
        "![购买流程图](images/flow.png)\n\n"
        "> 图示说明（界面示意图，图中数值为示例）：待看图补充——flow.png\n"
    )
    (tmp_path / "shop.md").write_text(raw_md, encoding="utf-8")

    def _mock_vision(img_path: Path, alt: str, ctx: str) -> dict[str, Any]:
        if img_path.name == "ui_panel.png":
            return {"alt": "商店限购界面", "caption": "展示每日限购数量与钻石按钮", "is_ui_screenshot": True}
        return {"alt": "购买流程图", "caption": "玩家点击购买 -> 校验余额 -> 发放道具", "is_ui_screenshot": False}

    agent = RestrictedDocumentReviewAgent(
        settings=IngestionSettings(source_dir=tmp_path),
        vision_caller=_mock_vision,
    )
    bundle = MarkdownDocChunker().parse("shop.md", "shop.md", raw_md)
    result = agent.review("shop.md", raw_md, tmp_path, clean_stats={"heading_fixes": []}, bundle=bundle)

    assert len(result.image_patches) == 2
    ui_patch = [p for p in result.image_patches if p.image == "images/ui_panel.png"][0]
    flow_patch = [p for p in result.image_patches if p.image == "images/flow.png"][0]
    assert UI_SCREENSHOT_EXAMPLE_NOTICE in ui_patch.caption
    assert UI_SCREENSHOT_EXAMPLE_NOTICE not in flow_patch.caption

    assert "每日限购 3 次，单价 100 钻石。" in result.patched_markdown
    assert "待看图补充" not in result.patched_markdown
    assert result.uncaptioned_image_count == 0
    assert "展示每日限购数量与钻石按钮（图中数值为示例）" in (tmp_path / "shop.md").read_text(encoding="utf-8")


def test_review_agent_no_vision_key_fallback_and_task_b_audit(tmp_path: Path) -> None:
    raw_md = (
        "# 数值设计\n\n"
        "## 概率配置\n"
        "掉率：120%\n"
        "攻击加成：10\n"
        "攻击加成：25\n"
        "剩余字段 {1} 与 TBD 待策划确认。\n\n"
        "![未配模型截图](images/missing_key.png)\n\n"
        "> 图示说明：待看图补充——missing_key.png\n"
    )
    settings = IngestionSettings(
        source_dir=tmp_path,
        chunk_max_chars=20,
        vision_provider="",
        vision_api_key="",
    )
    agent = RestrictedDocumentReviewAgent(settings=settings)
    bundle = MarkdownDocChunker(min_chars=500, max_chars=20).parse("num.md", "num.md", raw_md)
    result = agent.review(
        "num.md",
        raw_md,
        tmp_path,
        clean_stats={"heading_fixes": [{"title": "概率配置", "raw": 4, "normalized": 2}]},
        bundle=bundle,
    )

    assert len(result.warnings) >= 1
    assert len(result.image_patches) == 1
    assert result.image_patches[0].used_fallback is True
    assert UI_SCREENSHOT_EXAMPLE_NOTICE in result.image_patches[0].caption
    assert result.audit_report.heading_fixes[0]["raw"] == 4
    assert "{1}" in result.audit_report.placeholders
    assert "TBD" in result.audit_report.placeholders
    assert any("120%" in r for r in result.audit_report.numeric_risks)
    assert any("攻击加成" in r for r in result.audit_report.numeric_risks)
    assert len(result.audit_report.chunk_split_risks) >= 1
