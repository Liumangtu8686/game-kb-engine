"""同源测试载体：只从CANON读取对象、单位、数值与选择器。"""
from __future__ import annotations


def selector_text(selector: dict) -> str:
    return ", ".join(f"{k}={v}" for k,v in selector.items())


def case_text(context: object, key: str) -> str:
    if key == "resource_cycle_yield":
        entry = next(e for e in context.canon["evolution"] if e["key"] == key)
        parts = [f"{v}（{n}）" for v,n in entry["values"].items()]
        return (f"**{key}｜跨版本演进留档**：`{entry['table']}.{entry['column']}`，"
                f"`{selector_text(entry['selector'])}`："+" → ".join(parts)+
                "。这些是同一资源周期产量的版本对照，不把历史产量用于当前结算。"
                "当前参数以MySQL starfield_cfg为准；档案只说明演进，不能恢复未留档的其他节点数值。")
    case = context.case(key)
    doc = case["document"]
    symbol = context.canon["units"][doc["unit"]]["symbol"]
    if doc["unit"] == "count":
        symbol = symbol.split("或")[0]
    target = f"`{case['table']}.{case['column']}`，`{selector_text(case['selector'])}`"
    object_name = doc["object"]
    if case["kind"] == "example_difference":
        return (f"**{key}｜规则讲解示例**：{object_name}。示例口径：{case['dimension']} {doc['value']} {symbol}。"
                f"此处仅用示例解释机制，不声称这是当前线上值；现行值以 {target} 为准。"
                "回答当前参数时应查库并显式区分示例与实配，不能直接把示例写入执行请求。")
    if key == "D08":
        entry = next(e for e in context.canon["evolution"] if e["key"]=="alliance_research_fee")
        before = entry["values"]["V1.0"]
        return (f"**{key}｜历史版本留档**：{object_name}。V1.0 留档基线 {before} {symbol}（未开放）；"
                f"{doc['version']} 历史文档留档 {doc['value']} {symbol}。"
                f"V1.2 现行值以 {target} 为准。历史记录解释当时设计与生效背景，"
                "不是当前价格，也不是文档错误；查当前科研消耗时必须指定对象和版本。")
    if case["kind"] == "historical_difference":
        return (f"**{key}｜历史版本留档**：{object_name}。{doc['version']} 历史文档留档{case['dimension']} "
                f"{doc['value']} {symbol}；V1.2 现行值以 {target} 为准。"
                "档案保存当时口径，当前库只存现行配置；不能把这条历史概率套用到其他奖池。")
    if case["kind"] == "equivalent_units":
        value = f"{doc['value']}%" if doc["unit"]=="percent" else f"{doc['value']} {symbol}"
        factor = context.canon["units"]["basis_point"]["factor"]
        return (f"**{key}｜等价单位讲解**：{object_name}，等价百分比为 {value}。对应 {target}，"
                f"库表使用万分比；每个万分比单位表示比例 {factor}，百分比需按单位字典归一化。"
                f"真值参考为 {case['database']['value']} 万分比，与百分比表示等价，不产生差异告警；"
                "现行值仍以实际查询为准，对比前先确认奖池对象。")
    return (f"**{key}｜同域不同对象正确值**：{object_name}，现行对应参考值 {doc['value']} {symbol}，"
            f"目标是 {target}。这是本批真值构建时参考，运行时仍以MySQL当前查询为准。"
            f"必须与 {context.canon['generation']['sample_objects'][0]} 对象清晰区分；另一个对象键与数值不同，"
            "不能因为同表、同字段或名称相近就把其首条结果替代本对象。")
