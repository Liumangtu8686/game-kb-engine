"""由原创真值生成确定性V1.2模拟行，不读取数据库或旧数据。"""
from __future__ import annotations

from pack_model import ENUMS, TableSpec, common_fields

ITEM_NAMES = ["氦辉矿", "晶纹合金", "航标芯", "跃迁尘", "舰装胶", "训练券",
              "研究晶片", "遗迹密钥", "修复凝胶", "补给匣", "导航图", "星盟徽记"]


def row_count(spec: TableSpec, canon: dict) -> int:
    gen = canon["generation"]
    if spec.name == "sx_txt_locale":
        return gen["locale_rows"]
    if spec.name == "sx_it_core":
        return gen["item_rows"]
    return gen["detail_rows"] if spec.detail else gen["main_rows"]


def text_id(spec: TableSpec, index: int) -> int:
    if spec.domain == "A":
        return 49 + index % 12
    if spec.domain == "H":
        return 73 + index % 12
    if spec.domain == "C":
        return 85 + index % 12
    if spec.name == "sx_it_core":
        return 1 + index % 48
    return 61 + index % 12


def text_value(spec: TableSpec, name: str, index: int, canon: dict) -> str:
    objects = canon["generation"]["sample_objects"]
    obj = objects[index % 12]
    if name == "rev_tag":
        return canon["current_version"]
    if name == "lang_s":
        return "zh-CN"
    if name == "body_s":
        if index < 48:
            return objects[index // 12] + ITEM_NAMES[index % 12]
        prefix = ["星港补给·", "星港规则·", "舰长·", "星区·"][(index - 48) // 12]
        return prefix + obj
    if name in {"cost_s", "parts_s", "reward_s"}:
        return f"item:{index % 48 + 1}*{index + 3}|item:{(index + 11) % 48 + 1}*{index + 5}"
    if name in {"need_s", "join_s"}:
        return f"port>={index % 4 + 1}&step>={index % 4 + 1}"
    if name == "rights_s":
        return ["invite", "invite|research", "invite|research|broadcast"][index % 3]
    if name == "gate_s":
        return "cross_expedition" if index == 0 else f"sector_access_{index + 1}"
    if name == "sku_s":
        return f"ORBIT-OFFER-{index + 1:03}"
    return f"模拟{obj}：{spec.purpose}适用第{index % 4 + 1}阶段"


def reference_value(spec: TableSpec, name: str, index: int) -> int:
    if name == "name_tid":
        return text_id(spec, index)
    if name == "body_tid":
        return 61 + index % 12
    if name == "prior_k":
        return max(0, index % 12)
    if name == "next_k":
        return index + 2 if index < 11 else 0
    if name in {"item_k", "out_k"}:
        return (index * 5 + index // 12) % 48 + 1
    if spec.name == "sx_cm_shelf" and name == "offer_k":
        return index % 9 + 1
    return index % 12 + 1


def scalar_value(spec: TableSpec, name: str, dtype: str, index: int, canon: dict) -> object:
    gen = canon["generation"]
    step = index // 12 + 1
    salt = sum(ord(c) for c in spec.name + name) % 17
    if name == "cfg_k":
        return index % 12 + 1 if spec.detail else index + 1
    if name == "simulated":
        return 1
    if "CHAR" in dtype or dtype == "TEXT":
        return text_value(spec, name, index, canon)
    if name in spec.relations:
        return reference_value(spec, name, index)
    if name == "step_n":
        return step if spec.detail else (index + 1) * 3
    if name.endswith("_b"):
        return 0 if index % 4 == 3 else 1
    if name.endswith("_e"):
        return list(canon["enums"].get(name, canon["enums"]["general_enum"]))[index % 3]
    if name.endswith("_ts"):
        offset = gen["window_s"] if name == "close_ts" else 0
        return gen["epoch_ts"] + (index % 12) * 86400 + offset
    if name.endswith("_ms"):
        return gen["latency_base_ms"] + (index + salt) * gen["latency_stride_ms"]
    if name.endswith("_s"):
        return gen["duration_base_s"] + (index + salt) * gen["duration_stride_s"]
    if name.endswith("_bp"):
        return 211 + (index + salt) * gen["probability_stride_bp"] % 4700
    if name.endswith("_pm"):
        return gen["coefficient_base_pm"] + (index + salt) * gen["coefficient_stride_pm"]
    if name == "fen_n" or name.endswith("_fen"):
        return gen["price_base_fen"] + (index + salt) * gen["price_stride_fen"]
    if name in {"rank_lo", "rank_hi"}:
        return index * 11 + (1 if name == "rank_lo" else 11)
    if name in {"open_day", "day_n", "digits_n"}:
        return index % (3 if name == "digits_n" else 12) + 1
    if name == "track_n":
        return index % 2 + 1
    if name.endswith("_lv") or name in {"unlock_n", "port_lv"}:
        return index % 4 + 1
    return gen["synthetic_numeric_base"] + (index + salt + step) * gen["synthetic_numeric_stride"]


def apply_truth(spec: TableSpec, row: dict, canon: dict) -> None:
    for evolution in canon["evolution"]:
        if spec.name == evolution["table"] and all(row[k] == v for k, v in evolution["selector"].items()):
            row[evolution["column"]] = evolution["values"][canon["current_version"]]
    for case in canon["cases"]:
        if spec.name == case["table"] and all(row[k] == v for k, v in case["selector"].items()):
            row[case["column"]] = case["database"]["value"]
    if spec.name == "sx_cm_offer":
        row["coin_e"] = 41
    if spec.name == "sx_sc_rank":
        row["cap_n"] = 1 + row["cfg_k"] % 3
    if spec.name == "sx_sc_union":
        row["join_lv"] = 2 + row["cfg_k"]
    if spec.name == "sx_sy_coin":
        row["scale_n"] = 100 if row["coin_e"] == 41 else 1
    if "warn_n" in row:
        row["warn_n"] = row["cap_n"] * 3 // 4


def seed_rows(spec: TableSpec, canon: dict) -> list[dict]:
    rows = []
    for index in range(row_count(spec, canon)):
        row = {name: scalar_value(spec, name, dtype, index, canon)
               for name, dtype, _ in common_fields(spec)}
        apply_truth(spec, row, canon)
        rows.append(row)
    return rows
