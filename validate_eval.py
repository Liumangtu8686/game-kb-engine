"""校验评测集 eval_dataset.jsonl 的期待值与结构完整性。

对照 index_manifest.json 与 parents.json 检查：
1. JSONL 格式、必填字段、ID 唯一性
2. expected_docs 是否存在于索引清单
3. expected_heading_paths 是否精准存在于 parents.json 且归属 expected_docs
   （若未命中，自动给出同文档内最接近的真实 heading_path 候选）
4. must_include_facts、expected_behavior 逻辑一致性与文档覆盖率统计

用法：
    python validate_eval.py
    python validate_eval.py --strict   # 存在告警或未替换槽位(user_replace)时也返回非零退出码
"""
import argparse
from collections import Counter
import difflib
import json
from pathlib import Path
import sys

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_EVAL = BASE_DIR / "eval_dataset.jsonl"
DEFAULT_MANIFEST = BASE_DIR / "index_manifest.json"
DEFAULT_PARENTS = BASE_DIR / "parents.json"

VALID_BEHAVIORS = {"answer", "point_out_conflict", "state_tbd_or_reserved", "refuse"}
VALID_STATUS = {"ready", "user_replace"}


def load_reference(manifest_path: Path, parents_path: Path):
    """加载索引文档集合与 parents.json 的章节路径索引。"""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    valid_docs = {d["doc_id"] for d in manifest.get("docs", [])}

    parents = json.loads(parents_path.read_text(encoding="utf-8"))
    all_paths = set()
    paths_by_doc = {}
    text_by_path = {}
    for p in parents.values():
        doc_id = p["doc_id"]
        hp = p["heading_path"]
        all_paths.add(hp)
        paths_by_doc.setdefault(doc_id, []).append(hp)
        text_by_path[hp] = text_by_path.get(hp, "") + "\n" + p.get("text", "")

    return valid_docs, all_paths, paths_by_doc, text_by_path


def suggest_paths(bad_path: str, expected_docs: list, paths_by_doc: dict, all_paths: set):
    """为拼写错误或层级意外嵌套的 heading_path 提供候选修正路径。"""
    pool = []
    for d in expected_docs:
        pool.extend(paths_by_doc.get(d, []))
    if not pool:
        pool = list(all_paths)

    leaf = bad_path.split(">")[-1].strip()
    suffix_hits = [p for p in pool if leaf and p.split(">")[-1].strip() == leaf]
    if suffix_hits:
        return suffix_hits[:3]
    return difflib.get_close_matches(bad_path, pool, n=3, cutoff=0.45)


def validate_dataset(eval_path: Path, manifest_path: Path, parents_path: Path):
    valid_docs, all_paths, paths_by_doc, _ = load_reference(manifest_path, parents_path)

    errors = []
    warnings = []
    items = []
    seen_ids = set()
    covered_docs = set()

    with eval_path.open("r", encoding="utf-8") as f:
        for line_no, raw in enumerate(f, start=1):
            line = raw.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as e:
                errors.append(f"第 {line_no} 行 JSON 解析失败: {e}")
                continue
            items.append(item)

            eid = item.get("id") or f"line_{line_no}"
            if not item.get("id"):
                errors.append(f"第 {line_no} 行缺少 id 字段")
            elif eid in seen_ids:
                errors.append(f"{eid} (第 {line_no} 行): id 重复")
            seen_ids.add(eid)

            if not str(item.get("question", "")).strip():
                errors.append(f"{eid}: question 不能为空")

            status = item.get("slot_status", "ready")
            if status not in VALID_STATUS:
                warnings.append(f"{eid}: 未知 slot_status={status!r}")

            behavior = item.get("expected_behavior", "")
            if behavior not in VALID_BEHAVIORS:
                errors.append(f"{eid}: 非法 expected_behavior={behavior!r}")

            exp_docs = item.get("expected_docs", [])
            exp_paths = item.get("expected_heading_paths", [])
            facts = item.get("must_include_facts", [])

            for doc_id in exp_docs:
                if doc_id not in valid_docs:
                    close = difflib.get_close_matches(doc_id, list(valid_docs), n=2, cutoff=0.5)
                    hint = f"（相近文档: {close}）" if close else ""
                    errors.append(f"{eid}: expected_docs 中的文档不存在 -> {doc_id!r} {hint}")
                else:
                    covered_docs.add(doc_id)

            doc_path_set = {hp for d in exp_docs for hp in paths_by_doc.get(d, [])}
            for hp in exp_paths:
                if hp not in all_paths:
                    cands = suggest_paths(hp, exp_docs, paths_by_doc, all_paths)
                    hint = f" | 建议改为: {cands}" if cands else ""
                    errors.append(
                        f"{eid}: expected_heading_paths 不存在于 parents.json -> {hp!r}{hint}"
                    )
                elif exp_docs and hp not in doc_path_set:
                    warnings.append(
                        f"{eid}: 章节路径 {hp!r} 存在于库中，但不属于当前 expected_docs={exp_docs}"
                    )

            if behavior in {"answer", "point_out_conflict"} and not exp_docs:
                warnings.append(f"{eid}: expected_behavior={behavior} 但 expected_docs 为空")
            if behavior == "refuse" and exp_docs and item.get("is_unanswerable"):
                pass  # 局部缺配拒答题允许标注关联文档
            if not facts or not any(str(x).strip() for x in facts):
                warnings.append(f"{eid}: must_include_facts 为空")

    uncovered_docs = sorted(valid_docs - covered_docs)
    return {
        "items": items,
        "errors": errors,
        "warnings": warnings,
        "covered_docs": len(covered_docs),
        "total_docs": len(valid_docs),
        "uncovered_docs": uncovered_docs,
    }


def main():
    ap = argparse.ArgumentParser(description="校验 eval_dataset.jsonl 期待值")
    ap.add_argument("--eval-file", type=Path, default=DEFAULT_EVAL)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--parents", type=Path, default=DEFAULT_PARENTS)
    ap.add_argument("--strict", action="store_true", help="有告警或未替换槽位时也返回非零退出码")
    args = ap.parse_args()

    res = validate_dataset(args.eval_file, args.manifest, args.parents)
    items = res["items"]

    print(f"评测文件: {args.eval_file.name} | 总条目: {len(items)}")
    print("槽位状态:", dict(Counter(i.get("slot_status", "ready") for i in items)))
    print("类别分布:", dict(Counter(i.get("category", "") for i in items)))
    print("角色分布:", dict(Counter(i.get("role", "") for i in items)))
    print("预期行为:", dict(Counter(i.get("expected_behavior", "") for i in items)))
    print(f"文档覆盖: {res['covered_docs']} / {res['total_docs']}")
    if res["uncovered_docs"]:
        print("未覆盖文档:", res["uncovered_docs"])

    if res["errors"]:
        print(f"\n[ERROR] 共 {len(res['errors'])} 项错误:")
        for e in res["errors"]:
            print("  -", e)
    else:
        print("\n[OK] expected_docs 与 expected_heading_paths 全部校验通过，无路径错误。")

    if res["warnings"]:
        print(f"\n[WARN] 共 {len(res['warnings'])} 项提醒:")
        for w in res["warnings"]:
            print("  -", w)

    todo_cnt = sum(1 for i in items if i.get("slot_status") == "user_replace")
    if todo_cnt:
        print(f"\n[INFO] 尚有 {todo_cnt} 条 user_replace 槽位待你自定义并改为 ready。")

    has_err = bool(res["errors"])
    if args.strict and (has_err or res["warnings"] or todo_cnt > 0):
        sys.exit(1)
    if has_err:
        sys.exit(1)


if __name__ == "__main__":
    main()
