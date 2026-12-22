"""组合100个原创实体，补齐宽表与逻辑关联；没有显式外键。"""
import catalog_combat
import catalog_economy
import catalog_platform
import catalog_world
from pack_model import TableSpec

WIDE = {
    "sx_cm_offer": "badge_e:INT:促销徽记;sort_n:INT:货架顺序;need_lv:INT:星港门槛;open_day:INT:开服开放日;begin_ts:BIGINT:销售开始Unix秒;close_ts:BIGINT:销售结束Unix秒;tax_pm:INT:展示含税千分比;bonus_bp:INT:赠送倍率万分比;first_b:TINYINT:首购标记;refund_b:TINYINT:允许补发;mail_k:BIGINT:投递邮件键;cap_n:INT:库存上限;route_k:BIGINT:跨服路由键;sku_s:VARCHAR(64):原创货号;need_s:VARCHAR(240):购买前置串;reward_s:TEXT:奖励说明串",
    "sx_hr_core": "speed_n:INT:先手速度;focus_n:INT:专注;energy_n:INT:战斗能量;crit_bp:INT:暴击率万分比;dodge_bp:INT:闪避率万分比;guard_bp:INT:格挡率万分比;skill_k:BIGINT:初始技能键;talent_k:BIGINT:天赋起点;bond_k:BIGINT:羁绊起点;cap_n:INT:等级上限;cost_s:VARCHAR(240):晋升消耗串;need_s:VARCHAR(240):获得条件串;unlock_n:INT:解锁星港级;skin_e:INT:外观枚举;voice_e:INT:声音枚举;range_n:INT:攻击距离;mass_n:INT:编队重量;morale_n:INT:士气;on_b:TINYINT:招募开关",
    "sx_mp_boss": "def_n:INT:首领防御;rage_n:INT:狂暴阈值;phase_n:INT:阶段数;round_n:INT:回合上限;cap_n:INT:同时集结上限;cd_s:INT:重复挑战冷却秒;need_lv:INT:参与等级;begin_ts:BIGINT:首领窗口开始Unix秒;close_ts:BIGINT:首领窗口结束Unix秒;skill_k:BIGINT:首领技能键;effect_k:BIGINT:环境效果键;pool_k:BIGINT:首领掉落池;mail_k:BIGINT:结算邮件键;scout_b:TINYINT:可侦察;join_s:VARCHAR(240):集结参与条件串;reward_s:TEXT:参与奖励串;rank_e:INT:伤害排名方式",
    "sx_bt_rule": "hp_n:INT:基础耐久;speed_n:INT:先手速度;hit_bp:INT:基础命中万分比;dodge_bp:INT:基础闪避万分比;crit_pm:INT:暴击伤害千分比;guard_pm:INT:格挡减伤千分比;pen_n:INT:穿透;resist_n:INT:抗性;rage_n:INT:怒气上限;energy_n:INT:能量上限;atk_cap:INT:攻击叠加上限;def_cap:INT:防御叠加上限;heal_pm:INT:治疗效率千分比;shield_pm:INT:护盾效率千分比;fuel_n:INT:战斗燃料;load_n:INT:战利品负载;retreat_s:INT:撤退等待秒;draw_s:INT:平局时限秒;stun_ms:INT:眩晕时长毫秒;sync_ms:INT:状态同步毫秒;tick_s:INT:结算周期秒;wound_bp:INT:重伤比例万分比;loss_bp:INT:损失比例万分比;loot_bp:INT:掠夺比例万分比;morale_n:INT:士气基础;combo_n:INT:连击上限;target_n:INT:目标数量;zone_e:INT:战区枚举;lane_e:INT:阵形枚举;rule_e:INT:冲突策略;on_b:TINYINT:规则开关;need_s:VARCHAR(240):生效条件串;reward_s:TEXT:结算奖励串;note_s:VARCHAR(160):原创结算说明",
}
FIELD_TARGETS = {
    "name_tid": "sx_txt_locale.cfg_k", "body_tid": "sx_txt_locale.cfg_k",
    "offer_k": "sx_cm_offer.cfg_k", "bundle_k": "sx_rw_bundle.cfg_k",
    "daily_k": "sx_rw_bundle.cfg_k", "gift_k": "sx_rw_bundle.cfg_k",
    "free_k": "sx_rw_bundle.cfg_k", "paid_k": "sx_rw_bundle.cfg_k",
    "item_k": "sx_it_core.cfg_k", "out_k": "sx_it_core.cfg_k",
    "mail_k": "sx_sc_mail.cfg_k", "season_k": "sx_ev_season.cfg_k",
    "site_k": "sx_ct_site.cfg_k", "effect_k": "sx_sk_effect.cfg_k",
    "sector_k": "sx_mp_sector.cfg_k", "node_k": "sx_mp_node.cfg_k",
    "pool_k": "sx_rw_pool.cfg_k", "hero_k": "sx_hr_core.cfg_k",
    "peer_k": "sx_hr_core.cfg_k", "skill_k": "sx_sk_core.cfg_k",
    "talent_k": "sx_hr_talent.cfg_k", "bond_k": "sx_hr_bond.cfg_k",
    "equip_k": "sx_eq_core.cfg_k", "quest_k": "sx_qt_core.cfg_k",
    "guide_k": "sx_qt_guide.cfg_k", "next_k": "sx_qt_guide.cfg_k",
    "relic_k": "sx_dg_relic.cfg_k", "npc_k": "sx_mp_npc.cfg_k",
    "union_k": "sx_sc_union.cfg_k", "route_k": "sx_ex_route.cfg_k",
    "gate_k": "sx_ex_gate.cfg_k", "player_k": "sx_ac_profile.cfg_k",
}
DETAIL_PARENTS = {"sx_rw_line":"sx_rw_bundle", "sx_rw_weight":"sx_rw_pool",
                  "sx_ct_level":"sx_ct_site", "sx_rs_level":"sx_rs_person",
                  "sx_hr_level":"sx_hr_core", "sx_hr_star":"sx_hr_core",
                  "sx_sk_level":"sx_sk_core", "sx_eq_level":"sx_eq_core",
                  "sx_dg_wave":"sx_dg_relic", "sx_ev_track":"sx_ev_season"}


def all_specs() -> list[TableSpec]:
    tables = sum((m.specs() for m in (catalog_economy, catalog_combat,
                                   catalog_world, catalog_platform)), [])
    for spec in tables:
        if spec.name in WIDE:
            spec.fields += [tuple(s.split(":", 2)) for s in WIDE[spec.name].split(";")]
        for field, _, _ in spec.fields:
            if field in FIELD_TARGETS:
                spec.relations.setdefault(field, FIELD_TARGETS[field])
        if spec.name != "sx_txt_locale":
            spec.relations["name_tid"] = FIELD_TARGETS["name_tid"]
        if spec.name in DETAIL_PARENTS:
            spec.relations["cfg_k"] = DETAIL_PARENTS[spec.name] + ".cfg_k"
        if spec.name == "sx_sc_mail":
            spec.relations["body_tid"] = FIELD_TARGETS["body_tid"]
        if spec.name == "sx_ct_prereq":
            spec.relations["prior_k"] = "sx_ct_site.cfg_k"
        if spec.name == "sx_hr_talent":
            spec.relations["prior_k"] = "sx_hr_talent.cfg_k"
        if spec.name == "sx_rs_person":
            spec.relations["prior_k"] = "sx_rs_person.cfg_k"
        if spec.name == "sx_qt_core":
            spec.relations["prior_k"] = "sx_qt_core.cfg_k"
        if spec.name == "sx_cm_chain":
            spec.relations["prior_k"] = "sx_cm_offer.cfg_k"
    return tables
