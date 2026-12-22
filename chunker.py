"""结构感知父子切块。

父块：大章（##）与小节（###）原文，只存不向量化，检索命中后展开作答。
子块：原子单元打包（target=500/max_size=800），唯一建向量的层。
每个子块带 parent_id（所属小节）、chapter_id（所属大章）、section_ids
（跨节打包时涉及的全部小节），父子关系靠 id 不靠标题字符串。
"""
import hashlib
import re
from pathlib import Path


def content_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def split_by_headings(text):
    """按标题拆节，返回 [(level, title, body), ...]"""
    sections = []
    cur_level, cur_title, cur_lines = 0, None, []
    for line in text.splitlines():
        m = re.match(r"^(#{1,3}) (.+)$", line)
        if m:
            if cur_title is not None:
                sections.append((cur_level, cur_title, "\n".join(cur_lines)))
            cur_level = len(m.group(1))
            cur_title = m.group(2).strip()
            cur_lines = []
        else:
            cur_lines.append(line)
    if cur_title is not None:
        sections.append((cur_level, cur_title, "\n".join(cur_lines)))
    return sections


def split_table(block, max_size):
    """超长表格按行拆，每块重复表头和分隔行"""
    lines = block.splitlines()
    if len(lines) < 3 or not lines[0].strip().startswith("|"):
        return [block]
    header, rows = lines[:2], lines[2:]
    parts, cur = [], list(header)
    for row in rows:
        if len("\n".join(cur + [row])) > max_size and len(cur) > 2:
            parts.append("\n".join(cur))
            cur = list(header)
        cur.append(row)
    if len(cur) > 2:
        parts.append("\n".join(cur))
    return parts or [block]


def _atomic_blocks(body):
    """正文拆原子单元：段落/列表/表格/图片+图注，判定依据是空行。
    Markdown 里空行是段落分隔符；列表多行无空行整组一单元；
    表格行间无空行整表一单元；图片与图注间有空行，专门合并。"""
    blocks = re.split(r"\n\s*\n", body.strip())
    out, i = [], 0
    while i < len(blocks):
        block = blocks[i]
        if (block.strip().startswith("![") and i + 1 < len(blocks)
                and blocks[i + 1].strip().startswith(">")):
            block = block + "\n" + blocks[i + 1]
            i += 1
        out.append(block)
        i += 1
    return out


def _merge_short_tail(children):
    """尾巴合并：最后一块 <120 字并入前一块，父子归属取并集。"""
    if len(children) >= 2 and len(children[-1]["text"]) < 120:
        last, prev = children.pop(), children.pop()
        prev["text"] += "\n\n" + last["text"]
        prev["section_ids"] += [s for s in last["section_ids"]
                                if s not in prev["section_ids"]]
        prev["heading_path"] += [t for t in last["heading_path"]
                                 if t not in prev["heading_path"]]
        children.append(prev)


def parse_document(doc_id, text, target=500, max_size=800, min_size=250):
    """一篇文档 -> {"parents": [...], "children": [...]}。

    parents: 大章/小节父块 dict，含 parent_id/level/heading_path/text/hash。
    children: 子块 dict，含 heading_path/text/parent_id/chapter_id/section_ids。
    父块 id 用节序号不用标题名，标题改名 id 不变。
    """
    # 文档级父块：整篇原文，问整套系统设计时展开到这一层
    parents = [{"parent_id": f"{doc_id}#DOC", "doc_id": doc_id, "level": 0,
                "heading_path": doc_id, "text": text.strip()}]
    units = []
    path, chapter_id, chapter_no, section_no = [], "", 0, 0
    chapter_parent = None  # 当前大章父块，子节正文要并进它

    for level, title, body in split_by_headings(text):
        if level == 1:
            path = [title]
            chapter_id, chapter_parent = "", None
            node_id = f"{doc_id}#DOC"  # 一级标题下正文归文档级父块
            parents[0]["heading_path"] = title
        elif level == 2:
            chapter_no += 1
            section_no = 0
            path = path[:1] + [title]
            chapter_id = f"{doc_id}#C{chapter_no}"
            node_id = chapter_id
            chapter_parent = {
                "parent_id": node_id, "doc_id": doc_id, "level": 2,
                "heading_path": " > ".join(path),
                "text": f"## {title}\n{body.strip()}",
            }
            parents.append(chapter_parent)
        else:
            section_no += 1
            path = path[:2] + [title]
            node_id = f"{chapter_id}S{section_no}" if chapter_id else f"{doc_id}#S{section_no}"
            parents.append({
                "parent_id": node_id, "doc_id": doc_id, "level": 3,
                "heading_path": " > ".join(path),
                "text": f"### {title}\n{body.strip()}",
            })
            if chapter_parent is not None:
                chapter_parent["text"] += f"\n\n### {title}\n{body.strip()}"
        if not body.strip():
            continue  # 空节只留标题进路径，不成单元
        for block in _atomic_blocks(body):
            for part in split_table(block, max_size):
                units.append({
                    "level": level, "path": list(path), "text": part,
                    "section_id": node_id, "chapter_id": chapter_id,
                })

    # 空父块（只有标题、无正文无子节）不落盘，展开取到也没内容
    parents = [p for p in parents if len(p["text"].splitlines()) > 1]
    for p in parents:
        p["char_len"] = len(p["text"])
        p["content_hash"] = content_hash(p["text"])

    # ---- 子块打包：原子单元顺序攒成子块 ----
    # cur = 当前正在攒的子块里已装的单元列表；children = 已封好的子块
    # SEP 是单元间的分隔符（空行），拼正文时插在单元之间，长度 2 个字符
    SEP = "\n\n"
    children, cur = [], []

    def seal():
        """封块：把 cur 里攒的单元定成一个子块，清空 cur 开下一块。"""
        nonlocal cur  # cur 是外层变量，赋值清空必须声明 nonlocal
        if not cur:
            return  # 空块不封，避免产出空子块
        # 正文 = 单元文本用空行拼起来
        body = SEP.join(u["text"] for u in cur)
        # 统计每个小节给这块贡献了多少字：{section_id: 字数}
        # 子块可能横跨多个小节，贡献最多的小节就是它的主父块
        contrib = {}
        for u in cur:
            contrib[u["section_id"]] = contrib.get(u["section_id"], 0) + len(u["text"])
        # 收集这块涉及的节标题（去重、保序），拼 heading_path 用
        titles = []
        for u in cur:
            if u["path"][-1] not in titles:
                titles.append(u["path"][-1])
        children.append({
            # 路径 = 祖先（文档名+大章）+ 本块涉及的节标题
            "heading_path": cur[0]["path"][:-1] + titles,
            "text": body,
            # max 按 contrib 的值（字数）取最大的键，就是贡献最多的小节
            "parent_id": max(contrib, key=contrib.get),
            "chapter_id": cur[0]["chapter_id"],
            "section_ids": list(contrib),  # 涉及的全部小节
        })
        cur = []  # 清空，开始攒下一块

    for unit in units:
        # 当前块已装字数 = 拼好的正文长度 + 预留一个分隔符
        # （下一个单元装进来时，前面要加一个空行 SEP，占 2 字符）
        cur_len = len(SEP.join(u["text"] for u in cur)) + (len(SEP) if cur else 0)
        # 条件1 跨大章：新单元属于新大章（level<=2）且当前块够大
        # （>=min_size=250）就封块；不够大继续合并，避免小碎块
        if cur and unit["level"] <= 2 and cur_len >= min_size:
            seal()
            cur_len = 0
        # 条件2 硬上限：装进这个单元会超过 max_size=800，先封旧块
        if cur and cur_len + len(unit["text"]) > max_size:
            seal()
        cur.append(unit)  # 把单元装进当前块
        # 条件3 软目标：装完达到 target=500 就封块
        # +len(SEP) 是和 cur_len 同口径（预留分隔符），保证判定一致
        if len(SEP.join(u["text"] for u in cur)) + len(SEP) >= target:
            seal()
    seal()  # 循环结束，把最后一块封上

    _merge_short_tail(children)
    return {"parents": parents, "children": children}


def main():
    docs, preview = [], []
    for path in sorted(Path("data").rglob("*.md")):
        doc = parse_document(path.name, path.read_text(encoding="utf-8"))
        docs.append((path.name, doc))
        preview.append(f"\n# {path.name}：父块{len(doc['parents'])} "
                       f"子块{len(doc['children'])}")
        for p in doc["parents"]:
            preview.append(f"\n## 父块 {p['parent_id']} [{p['heading_path']}] "
                           f"{p['char_len']}字 hash={p['content_hash']}\n{p['text']}")
        for i, c in enumerate(doc["children"]):
            preview.append(f"\n## 子块 {path.name}#{i} "
                           f"[{' > '.join(c['heading_path'])}] {len(c['text'])}字 "
                           f"parent={c['parent_id']} chapter={c['chapter_id']} "
                           f"sections={','.join(c['section_ids'])}\n{c['text']}")
    Path("chunks_preview.md").write_text("\n".join(preview), encoding="utf-8")

    children = [c for _, d in docs for c in d["children"]]
    parents = [p for _, d in docs for p in d["parents"]]
    lengths = sorted(len(c["text"]) for c in children)
    parent_ids = {p["parent_id"] for p in parents}
    print(f"文档 {len(docs)} 篇 | 子块 {len(children)} | 父块 {len(parents)}"
          f"（文档级 {sum(1 for p in parents if p['level'] == 0)} + "
          f"大章 {sum(1 for p in parents if p['level'] == 2)} + "
          f"小节 {sum(1 for p in parents if p['level'] == 3)}）")
    print(f"子块字数 中位数 {lengths[len(lengths) // 2]} "
          f"最长 {lengths[-1]} 最短 {lengths[0]}")
    for lo, hi in [(0, 200), (200, 400), (400, 600),
                   (600, 800), (800, 1000), (1000, 99999)]:
        print(f"  {lo}-{hi}字: {sum(1 for x in lengths if lo <= x < hi)}块")
    plens = sorted(p["char_len"] for p in parents)
    print(f"父块字数 中位数 {plens[len(plens) // 2]} 最长 {plens[-1]} "
          f"最短 {plens[0]}，超2000字 {sum(1 for x in plens if x > 2000)}个"
          f"（展开时靠证据预算截断）")
    print(f"跨节子块 {sum(1 for c in children if len(c['section_ids']) > 1)}"
          f"/{len(children)}，parent_id 找不到父块的子块 "
          f"{sum(1 for c in children if c['parent_id'] not in parent_ids)}")
    print("\n每篇文档（父块/子块）:")
    for name, d in docs:
        print(f"  {name}: {len(d['parents'])}/{len(d['children'])}")

    name, doc = docs[0]
    print(f"\n示例《{name}》前3个子块:")
    for i, c in enumerate(doc["children"][:3]):
        print(f"  子块#{i} {len(c['text'])}字 parent={c['parent_id']} "
              f"[{ ' > '.join(c['heading_path'])}]")
        print("   ", c["text"][:120].replace("\n", " "))
    print("\n全部父块+子块明细已写入 chunks_preview.md")


if __name__ == "__main__":
    main()
