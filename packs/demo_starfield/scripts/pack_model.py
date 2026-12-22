"""《星域远征》模拟配置模型；不读取旧项目业务资料。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATABASE = "starfield_cfg"
ROWS_MAIN = 12
ROWS_DETAIL = 48
QUOTAS = {
    "商业化/礼包与商城": 12, "战斗与结算": 9, "角色与技能成长": 9,
    "道具与奖励": 9, "通用系统参数": 8, "地图与资源采集": 7,
    "城建与生产队列": 6, "活动与赛季": 6, "任务与新手引导": 4,
    "副本与关卡": 4, "邮件与社交通知": 4, "军队与招募训练": 3,
    "竞技与排行榜": 3, "装备与制造": 3, "科技与研究": 3,
    "专用扩展控制表": 3, "本地化与界面表现": 3,
    "账号与玩家状态": 2, "运行记录与统计": 2,
}
ENUMS = {"state_e": [11, 23, 37], "tier_e": [2, 5, 8],
         "coin_e": [17, 29, 41], "role_e": [13, 31, 47],
         "lane_e": [3, 7, 11], "rule_e": [19, 43, 67]}


@dataclass
class TableSpec:
    name: str
    purpose: str
    domain: str
    category: str
    fields: list[tuple[str, str, str]]
    detail: bool = False
    relations: dict[str, str] = field(default_factory=dict)


def make_specs(category: str, domain: str, definitions: list[tuple]) -> list[TableSpec]:
    result = []
    for name, purpose, field_dsl, *options in definitions:
        fields = [tuple(s.split(":", 2)) for s in field_dsl.split(";")]
        opts = options[0] if options else {}
        result.append(TableSpec(name, purpose, domain, category, fields, **opts))
    return result


def common_fields(spec: TableSpec) -> list[tuple[str, str, str]]:
    fields = [("cfg_k", "BIGINT", "原创配置或对象键")]
    if spec.name != "sx_txt_locale":
        fields.append(("name_tid", "BIGINT", "中文名文本键，关联模拟文本库"))
    fields += [("rev_tag", "VARCHAR(8)", "当前生效版本，仅V1.2"),
               ("simulated", "TINYINT", "模拟数据标识，固定为真")]
    return fields + spec.fields


def primary_columns(spec: TableSpec) -> list[str]:
    return ["cfg_k", "step_n"] if spec.detail else ["cfg_k"]
