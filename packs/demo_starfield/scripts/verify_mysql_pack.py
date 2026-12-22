"""静态SQL解析、自检及机器清单生成；不连接MySQL。"""
from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path

import yaml

from pack_model import ROOT
from query_checks import verify_queryability
from sql_pack_parser import parse_pack
from verify_rules import require, validate_files, validate_relations, validate_structure, validate_truth

LOGGER = logging.getLogger(__name__)


def sensitive_scan(root: Path, files: list[str], words: list[str]) -> dict:
    paths = files + ([os.environ["STARFIELD_SENSITIVE_WORDS_FILE"]]
                     if os.environ.get("STARFIELD_SENSITIVE_WORDS_FILE") else [])
    terms = list(words) + json.loads(os.environ.get("STARFIELD_SENSITIVE_WORDS_JSON", "[]"))
    for filename in paths:
        terms.extend(Path(filename).read_text(encoding="utf-8-sig").splitlines())
    require(all(isinstance(w,str) for w in terms), "敏感词输入必须为字符串列表")
    terms = list({w.strip().casefold() for w in terms if w.strip()})
    hits = 0
    scanned = 0
    for path in root.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        if path.suffix.lower() == ".png":
            require(path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "非有效PNG文件头")
            # 图内全文在IMAGE_MANIFEST中参与词扫描；像素/CRC由文档校验器验证。
            continue
        try:
            text = path.read_text(encoding="utf-8").casefold()
        except UnicodeDecodeError:
            raise ValueError("包中出现未审计的二进制文件") from None
        scanned += 1
        hits += sum(term in text for term in terms)
    require(hits == 0, "敏感词扫描未通过；为避免泄露，不输出命中词")
    return {"configured_term_count":len(terms), "scanned_files":scanned,
            "hits":hits, "status":"passed" if terms else "not_configured"}


def verify_readonly_template(root: Path) -> None:
    text = (root / "mysql/init/99_readonly_user.sql").read_text(encoding="utf-8")
    require("GRANT SELECT, SHOW VIEW ON `starfield_cfg`.*" in text, "只读授权范围不符")
    require("'${STARFIELD_RO_PASSWORD}'" in text, "密码必须是环境变量占位符")
    require(text.count("GRANT ") == 1 and "ALL PRIVILEGES" not in text, "禁止额外授权")


def write_manifest(root: Path, tables: list[dict]) -> None:
    lines = ['{"simulated":true,"database":"starfield_cfg","tables":[']
    lines += [json.dumps(t, ensure_ascii=False, separators=(",",":")) + ("," if i<len(tables)-1 else "")
              for i,t in enumerate(tables)]
    lines += ["]}"]
    (root / "mysql/TABLE_MANIFEST.json").write_text("\n".join(lines)+"\n", encoding="utf-8")


def run(root: Path, sensitive_files: list[str], sensitive_words: list[str]) -> dict:
    canon = yaml.safe_load((root / "CANON_TRUTH.yaml").read_text(encoding="utf-8"))
    pack = parse_pack(root / "mysql/init")
    report = {"simulated":True, "status":"passed", "mode":"static_mysql_ast_and_in_memory_sqlite"}
    report.update(validate_structure(pack, canon))
    report["logical_relation_count"] = validate_relations(pack)
    report["truth_cases"] = validate_truth(pack, canon)
    report["query_nonempty_rows"] = verify_queryability(pack)
    verify_readonly_template(root)
    report["sensitive_scan"] = sensitive_scan(root, sensitive_files, sensitive_words)
    report.update(validate_files(root))
    write_manifest(root, sorted(pack.tables.values(), key=lambda t:t["table_name"]))
    report_path = root / "mysql/VERIFICATION_REPORT.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    report.update(validate_files(root))
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--sensitive-file", action="append", default=[])
    parser.add_argument("--sensitive-word", action="append", default=[])
    args = parser.parse_args()
    try:
        report = run(args.root.resolve(), args.sensitive_file, args.sensitive_word)
    except (ValueError, KeyError, OSError, TypeError) as exc:
        LOGGER.error("校验失败：%s", type(exc).__name__)
        raise SystemExit(1) from None
    LOGGER.info(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    main()
