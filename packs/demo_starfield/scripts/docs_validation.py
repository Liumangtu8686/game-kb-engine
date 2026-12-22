"""增量文档包结构与载体校验，不依赖文档生成器。"""
from __future__ import annotations

from collections import Counter
import re
from pathlib import Path

import yaml

from decimal import Decimal

REQUIRED={"doc_id","title","game","domain","version","doc_type","feature","simulated",
          "data_authority","related_docs","related_tables"}
IMAGE_RE=re.compile(r"!\[(图([^\s]+)[^\]]*)\]\(([^)\s]+)\)")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def read_document(path: Path) -> tuple[dict,str]:
    text=path.read_text(encoding="utf-8")
    parts=text.split("---",2)
    require(len(parts)==3 and not parts[0].strip(),"缺少YAML frontmatter")
    front=yaml.safe_load(parts[1])
    require(isinstance(front,dict),"frontmatter必须是映射")
    return front,parts[2].strip()


def body_chars(body: str) -> int:
    text=re.sub(r"!\[[^\]]*\]\([^)]+\)","",body)
    text=re.sub(r"<!--.*?-->","",text,flags=re.S)
    return len(re.sub(r"[\s#*`|>\[\]]","",text))


def validate_front(front: dict, context: object) -> None:
    require(REQUIRED <= set(front),"frontmatter必填项缺失")
    require(front["simulated"] is True,"文档必须显式标记模拟数据")
    require(front["game"]==context.canon["game"],"游戏名称错误")
    require(front["data_authority"]=="mysql_starfield_cfg","数据权威错误")
    require(front["domain"] in context.canon["domains"],"业务域未知")
    require(front["version"] in context.canon["versions"],"版本未知")
    require(isinstance(front["related_tables"],list) and bool(front["related_tables"]),"关联表不能为空")
    require(all(t in context.tables for t in front["related_tables"]),"关联表不在真实清单中")


def validate_fields(body: str, context: object) -> None:
    for table,column in re.findall(r"\b(sx_[a-z0-9_]+)(?:\.([a-z0-9_]+))?",body):
        require(table in context.tables,"正文出现清单以外的表名")
        if column:
            require(any(c["name"]==column for c in context.tables[table]["columns"]),"正文出现不存在的字段")


def validate_links(front: dict, body: str, index: dict) -> list:
    pending=[]
    for relation in front["related_docs"]:
        if isinstance(relation,dict):
            target=relation.get("doc_id","")
            if target in index:
                continue
            require(relation.get("status")=="pending_wave" and re.match(r"SF_[D-K]\d+",target),"无效跨批占位")
            pending.append(target)
        else:
            require(relation in index,"本批关联文档缺失")
    return pending


def validate_images_in_doc(path: Path, body: str, image_index: dict, knowledge: Path) -> list:
    referenced=[]
    for match in IMAGE_RE.finditer(body):
        relative=match.group(3)
        require(relative.startswith("../images/") and relative.endswith(".png"),"图片链接格式不兼容")
        target=(path.parent/relative).resolve()
        require(target.is_relative_to((knowledge/"images").resolve()),"图片路径越界")
        require(target.is_file() and target.name in image_index,"缺失图片或未登记图片")
        after=body[match.end():]
        caption=re.match(r"\n> \*\*【图"+re.escape(match.group(2))+r" 说明】\*\* ([^\n]+)",after)
        require(caption is not None,"图片后缺少紧邻结构化图注")
        record=image_index[target.name]
        transcript="；".join(record["text"].splitlines())
        require(transcript in caption.group(1),"图注未完整复述图内节点与条件")
        referenced.append(target.name)
    require(len(referenced)==len(re.findall(r"!\[",body)),"存在不可识别的图片引用")
    return referenced


def validate_carriers(documents: dict, context: object) -> list:
    records=[]
    for spec in context.documents:
        for key in spec["carriers"]:
            body=documents[spec["id"]][1]
            validate_carrier_text(body,context,key)
            records.append({"doc_id":spec["id"],"carrier":key,"passed":True})
    required={"D01","D02","D04","D07","D08","E02","O01","O02","resource_cycle_yield"}
    require(required <= {r["carrier"] for r in records},"本波测试载体覆盖不完整")
    return records


def validate_carrier_text(body: str, context: object, key: str) -> None:
    paragraphs=[p for p in body.split("\n\n") if f"**{key}｜" in p]
    require(len(paragraphs)==1,"测试载体段落缺失或重复："+key)
    text=paragraphs[0]
    if key=="resource_cycle_yield":
        entry=next(e for e in context.canon["evolution"] if e["key"]==key)
        require(f"{entry['table']}.{entry['column']}" in text,"产量字段错误")
        require(all(f"{v}（{n}）" in text for v,n in entry["values"].items()),"产量演进错误")
        return
    case=context.case(key)
    doc=case["document"]
    require(doc["object"] in text and f"{case['table']}.{case['column']}" in text,"对象或字段错误")
    require(all(f"{k}={v}" in text for k,v in case["selector"].items()),"对象选择器错误")
    require("为准" in text,"未注明现行权威")
    unit=context.canon["units"][doc["unit"]]["symbol"].split("或")[0]
    if case["kind"]=="example_difference":
        require(f"示例口径：{case['dimension']} {doc['value']} {unit}" in text,"示例值或作用域错误")
        require("不声称这是当前线上值" in text,"示例与线上混淆")
    elif case["kind"]=="historical_difference":
        require(f"{doc['value']} {unit}" in text and doc["version"] in text,"历史值或版本错误")
        require("历史版本留档" in text and "V1.2 现行值" in text,"历史与当前混淆")
        if key=="D08":
            entry=next(e for e in context.canon["evolution"] if e["key"]=="alliance_research_fee")
            require(f"V1.0 留档基线 {entry['values']['V1.0']} {unit}（未开放）" in text,"基础科研留档错误")
    elif case["kind"]=="equivalent_units":
        require(f"{doc['value']}%" in text and "等价" in text and "不产生差异告警" in text,"等价百分比错误")
        lhs=Decimal(str(doc["value"]))*Decimal(context.canon["units"][doc["unit"]]["factor"])
        rhs=Decimal(str(case["database"]["value"]))*Decimal(context.canon["units"][case["database"]["unit"]]["factor"])
        require(lhs==rhs,"单位归一化后不等价")
    else:
        require(f"现行对应参考值 {doc['value']} {unit}" in text and "清晰区分" in text,"不同对象防误报载体错误")


def validate_text_boxes(record: dict) -> None:
    boxes=record["text_boxes"]
    require(bool(boxes) and len(boxes)==record["text_box_count"],"缺少文字边界记录")
    for i,box in enumerate(boxes):
        require(0<=box[0]<box[2]<=record["width"] and 0<=box[1]<box[3]<=record["height"],"文字框越界")
        for prior in boxes[:i]:
            require(not (max(box[0],prior[0])<min(box[2],prior[2]) and
                         max(box[1],prior[1])<min(box[3],prior[3])),"文字框重叠")


def validate_document_set(paths: list, context: object, images: list, knowledge: Path) -> dict:
    documents={}
    records=[]
    references=[]
    pending=[]
    image_index={r["file"]:r for r in images}
    for path in paths:
        front,body=read_document(path)
        validate_front(front,context)
        require(front["doc_id"] not in documents,"重复文档标识")
        require(front["doc_id"]==path.stem,"文档标识与文件名不一致")
        documents[front["doc_id"]]=(front,body,path)
    for doc_id,(front,body,path) in documents.items():
        pending+=validate_links(front,body,documents)
        for link in re.findall(r"(?<!!)\[[^\]]+\]\(([^)]+\.md)\)",body):
            resolved=(path.parent/link).resolve()
            require(resolved.is_relative_to(knowledge.resolve()) and resolved.is_file(),"Markdown内部链接失效")
        validate_fields(body,context)
        require(context.canon["authority"]["policy"] in body,"正文缺少统一数值口径")
        headings=re.findall(r"^(#{1,6})\s+",body,re.M)
        require(len(headings)>=context.budget["min_headings"],"标题深度不足")
        require({2,3,4,5} <= {len(h) for h in headings},"必须覆盖2–5级标题")
        require(bool(re.search(r"^\|.*\|",body,re.M)),"缺少Markdown表格")
        require("待定项" in body and "异常" in body,"缺少待定与异常说明")
        refs=validate_images_in_doc(path,body,image_index,knowledge)
        references+=refs
        records.append({"doc_id":doc_id,"title":front["title"],"domain":front["domain"],
                        "version":front["version"],"doc_type":front["doc_type"],"body_chars":body_chars(body),
                        "headings":len(headings),"max_depth":max(map(len,headings)),"image_count":len(refs),
                        "path":path.relative_to(knowledge).as_posix()})
    require(set(references)==set(image_index),"存在未使用的孤立PNG")
    require(len(records)==context.budget["documents"],"文档总数不合预算")
    for field,budget_key in [("domain","domains"),("version","versions"),("doc_type","types")]:
        require(Counter(r[field] for r in records)==context.budget[budget_key],"文档配额不符："+field)
    mean=sum(r["body_chars"] for r in records)/len(records)
    require(mean>=context.budget["min_average_chars"],"平均正文字数不足")
    require(sum(r["image_count"]>0 for r in records)>=context.budget["min_illustrated_docs"],"带图文档不足")
    return {"document_count":len(records),"domain_counts":dict(Counter(r["domain"] for r in records)),
            "version_counts":dict(Counter(r["version"] for r in records)),
            "type_counts":dict(Counter(r["doc_type"] for r in records)),"average_body_chars":round(mean,2),
            "minimum_body_chars":min(r["body_chars"] for r in records),"documents_with_tables":len(records),
            "illustrated_documents":sum(r["image_count"]>0 for r in records),"image_references":len(references),
            "pending_wave":sorted(set(pending)),"documents":sorted(records,key=lambda r:r["doc_id"]),
            "carrier_checks":validate_carriers(documents,context)}
