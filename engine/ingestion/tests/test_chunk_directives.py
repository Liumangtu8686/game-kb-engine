"""Markdown 切分控制指令与待看图补充占位符清理单元测试。"""
from __future__ import annotations

from engine.ingestion.chunk_directives import build_clean_search_text, strip_uncaptioned_placeholders
from engine.ingestion.chunker import MarkdownDocChunker


def test_chunk_directive_ignore_marks_section_and_block() -> None:
    text = (
        "# 战斗系统\n\n"
        "## 修改记录\n"
        "<!-- chunk:ignore -->\n"
        "2026-01-01 初版修订。\n\n"
        "## 核心规则\n"
        "正常入库的核心伤害公式。\n\n"
        "<!-- chunk:ignore -->\n"
        "临时备注不入库。\n"
    )
    bundle = MarkdownDocChunker(min_chars=10, target_chars=40).parse("doc.md", "doc.md", text)

    ignored_parents = [p for p in bundle.parents if p.is_ignored]
    assert len(ignored_parents) == 1
    assert "修改记录" in ignored_parents[0].heading_path

    ignored_children = [c for c in bundle.children if c.is_ignored]
    active_children = [c for c in bundle.children if not c.is_ignored]
    assert any("初版修订" in c.content for c in ignored_children)
    assert any("临时备注不入库" in c.content for c in ignored_children)
    assert len(active_children) == 1
    assert "核心伤害公式" in active_children[0].content
    assert "chunk:ignore" not in active_children[0].search_text


def test_chunk_directive_merge_next_combines_sibling_sections() -> None:
    text = (
        "# 技能系统\n\n"
        "## 规则A\n"
        "<!-- chunk:merge-next -->\n"
        + ("攻击力加成的详细计算说明。" * 15)
        + "\n\n## 规则B\n"
        + ("暴击倍率触发条件与上限规则。" * 15)
        + "\n"
    )
    bundle = MarkdownDocChunker(target_chars=120, max_chars=200, min_chars=80).parse(
        "skill.md", "skill.md", text
    )
    assert len(bundle.children) == 1
    merged = bundle.children[0]
    assert "规则A" in merged.heading_path
    assert "规则B" in merged.heading_path
    assert "攻击力加成" in merged.content
    assert "暴击倍率" in merged.content
    assert "chunk:merge-next" not in merged.search_text


def test_chunk_directive_split_forces_boundary_without_tail_merge() -> None:
    text = (
        "# 道具系统\n\n"
        "## 背包规则\n"
        "第一段简短规则。\n\n"
        "<!-- chunk:split -->\n\n"
        "第二段独立短规则。\n"
    )
    bundle = MarkdownDocChunker(
        target_chars=500, max_chars=800, min_chars=50, tail_merge_chars=200
    ).parse("bag.md", "bag.md", text)
    assert len(bundle.children) == 2
    assert "第一段简短规则" in bundle.children[0].content
    assert "第二段独立短规则" in bundle.children[1].content
    assert "chunk:split" not in bundle.children[1].search_text


def test_strip_uncaptioned_placeholders_and_count() -> None:
    raw = (
        "# 商店界面\n\n"
        "## 商品列表\n"
        "![商店示意图（图中数值为示例）](images/shop.png)\n\n"
        "> 图示说明（界面示意图，图中数值为示例）：待看图补充——shop.png\n\n"
        "购买消耗钻石并刷新库存。\n"
    )
    cleaned, count = strip_uncaptioned_placeholders(raw)
    assert count == 1
    assert "待看图补充" not in cleaned
    assert "购买消耗钻石并刷新库存" in cleaned

    bundle = MarkdownDocChunker().parse("shop.md", "shop.md", raw)
    assert bundle.document.uncaptioned_image_count == 1
    assert bundle.children[0].uncaptioned_image_count == 1
    assert "待看图补充" not in bundle.children[0].search_text
    assert "待看图补充" not in build_clean_search_text(raw)
