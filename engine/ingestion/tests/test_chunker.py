"""MarkdownDocChunker 单元测试。"""
from __future__ import annotations

from engine.ingestion.chunker import MarkdownDocChunker


def test_chunker_is_deterministic_and_extracts_frontmatter() -> None:
    text = (
        "---\n"
        "version: V1.2\n"
        "system_module: battle\n"
        "---\n"
        "# 战斗系统设计\n\n"
        "## 基础流程\n\n"
        "### 回合判定\n"
        "玩家速度高的一方先手行动。\n\n"
        "```python\n"
        "# 代码注释不应切分为标题\n"
        "def turn():\n"
        "    return True\n"
        "```\n\n"
        "![战斗图](images/battle.png)\n\n"
        "> 图示说明：回合制先手判定。\n"
    )
    chunker = MarkdownDocChunker()
    b1 = chunker.parse("battle.md", "battle/battle.md", text)
    b2 = chunker.parse("battle.md", "battle/battle.md", text)

    assert b1.document.doc_hash == b2.document.doc_hash
    assert b1.document.version == "V1.2"
    assert b1.document.system_module == "battle"
    assert [p.parent_id for p in b1.parents] == [
        "battle.md#DOC",
        "battle.md#C1",
        "battle.md#C1S1",
    ]
    assert [p.content_hash for p in b1.parents] == [p.content_hash for p in b2.parents]
    assert len(b1.children) == len(b1.mappings) >= 1
    assert b1.children[0].child_id == "battle.md#0"
    assert b1.mappings[0].parent_id == b1.children[0].parent_id
    assert b1.mappings[0].version == "V1.2"
    assert "图示说明：回合制先手判定。" in b1.children[0].content


def test_chunker_splits_oversized_tables_preserving_header() -> None:
    rows = "\n".join(f"| 等级{i} | 消耗{i * 100}金币 | 产出{i * 10}资源 |" for i in range(1, 25))
    text = (
        "# 建筑数值表\n\n"
        "## 升级配置\n\n"
        "| 等级 | 升级消耗 | 每小时产出 |\n"
        "| --- | --- | --- |\n"
        f"{rows}\n"
    )
    chunker = MarkdownDocChunker(target_chars=250, max_chars=300, min_chars=100, tail_merge_chars=50)
    bundle = chunker.parse("table.md", "table.md", text)

    assert len(bundle.children) >= 2
    for child in bundle.children:
        assert "| 等级 | 升级消耗 | 每小时产出 |" in child.content
        assert child.parent_id in {p.parent_id for p in bundle.parents}
