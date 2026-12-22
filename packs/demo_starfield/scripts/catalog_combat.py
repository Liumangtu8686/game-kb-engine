"""原创战斗、角色、装备、训练与竞技目录。"""
from pack_model import make_specs


def specs() -> list:
    tables = make_specs("战斗与结算", "G", [
        ("sx_bt_rule", "舰队战斗基础伤害与结算规则", "atk_n:INT:基础攻击;def_n:INT:基础防御;crit_bp:INT:暴击概率万分比;round_n:INT:最大回合;frame_ms:INT:战斗步长毫秒"),
        ("sx_bt_match", "舰种克制效果矩阵", "atk_e:INT:进攻舰种;def_e:INT:防御舰种;gain_pm:INT:克制千分比;rule_e:INT:结算规则"),
        ("sx_bt_terrain", "战场地形对阵形影响", "tile_e:INT:地形枚举;speed_pm:INT:移速千分比;cover_bp:INT:掩护万分比;lane_e:INT:阵形通道"),
        ("sx_bt_settle", "胜负结算及返还策略", "win_e:INT:胜负枚举;bundle_k:BIGINT:结算奖励包;refund_pm:INT:损耗返还千分比;mail_k:BIGINT:战报模板键"),
        ("sx_bt_injury", "战损转伤与医疗容量", "wound_bp:INT:转伤万分比;cap_n:INT:医疗舱容量;heal_s:INT:单位治疗秒;fee_n:INT:治疗费用"),
        ("sx_bt_march", "星际行军耗时与返航", "speed_n:INT:航行速度;fuel_n:INT:航段燃料消耗;cd_s:INT:返航冷却秒;scout_b:TINYINT:允许侦察"),
        ("sx_bt_target", "索敌优先级与距离规则", "priority_n:INT:索敌优先级;range_n:INT:索敌距离;pick_e:INT:选择模式;need_s:VARCHAR(240):可选目标条件串"),
        ("sx_bt_shield", "护盾触发与吸收上限", "trigger_bp:INT:触发万分比;cap_n:INT:吸收上限;span_s:INT:护盾持续秒;cd_s:INT:再触发冷却秒"),
        ("sx_bt_aura", "阵形光环叠加与结算顺序", "effect_k:BIGINT:效果键;stack_n:INT:叠加层数;priority_n:INT:结算顺序;gain_pm:INT:光环千分比"),
    ])
    tables += make_specs("角色与技能成长", "H", [
        ("sx_hr_core", "舰长基础属性与职业", "role_e:INT:舰长职业;tier_e:INT:舰长品质;atk_n:INT:初始攻击;def_n:INT:初始防御;hp_n:INT:初始耐久"),
        ("sx_hr_level", "舰长升级经验与属性成长", "step_n:INT:舰长等级;xp_n:INT:累计所需经验;atk_n:INT:攻击成长;hp_n:INT:耐久成长", {"detail":True}),
        ("sx_hr_star", "舰长晋阶素材与技能解锁", "step_n:INT:晋阶等级;item_k:BIGINT:晋阶素材键;need_n:INT:素材数量;skill_k:BIGINT:解锁技能键", {"detail":True}),
        ("sx_sk_core", "技能施放与目标选择", "cd_s:INT:施放冷却秒;wind_ms:INT:前摇毫秒;effect_k:BIGINT:技能效果键;target_e:INT:技能目标枚举"),
        ("sx_sk_level", "技能等级倍率和升级代价", "step_n:INT:技能等级;gain_bp:INT:技能倍率万分比;need_n:INT:升级消耗;span_s:INT:效果持续秒", {"detail":True}),
        ("sx_sk_effect", "技能效果数值与叠加", "gain_pm:INT:效果千分比;stack_n:INT:效果叠加上限;span_s:INT:持续秒;rule_e:INT:覆盖规则"),
        ("sx_hr_talent", "舰长天赋前置与点数", "prior_k:BIGINT:前置天赋键;need_n:INT:消耗天赋点;effect_k:BIGINT:解锁效果键;branch_e:INT:天赋分支"),
        ("sx_hr_bond", "舰长组合羁绊激活", "hero_k:BIGINT:主舰长键;peer_k:BIGINT:搭配舰长键;effect_k:BIGINT:羁绊效果键;need_lv:INT:激活等级"),
        ("sx_hr_reset", "舰长重置的返还规则", "hero_k:BIGINT:舰长键;fee_n:INT:重置消耗;refund_pm:INT:材料返还千分比;cd_s:INT:重置冷却秒"),
    ])
    tables += make_specs("军队与招募训练", "D", [
        ("sx_tr_unit", "舰队兵种训练与基础战力", "tier_e:INT:兵种阶级;atk_n:INT:舰船攻击;hp_n:INT:舰船耐久;train_s:INT:单舰训练秒;item_k:BIGINT:训练资源道具"),
        ("sx_tr_recruit", "招募入口与舰长奖池", "pool_k:BIGINT:招募奖池键;lim_n:INT:批次招募上限;cost_s:VARCHAR(240):招募消耗串;cd_s:INT:免费招募冷却秒"),
        ("sx_tr_boost", "训练批量加速与领取冷却", "cd_s:INT:训练领取冷却秒;cut_s:INT:加速时长秒;lane_e:INT:适用训练队列;fee_n:INT:加速消耗"),
    ])
    tables += make_specs("竞技与排行榜", "G", [
        ("sx_ar_queue", "竞技匹配分差与等待", "gap_n:INT:初始分差范围;wait_ms:INT:扩圈等待毫秒;step_n:INT:扩圈分差;cap_n:INT:每日匹配上限"),
        ("sx_ar_band", "竞技排名区间发奖", "rank_lo:INT:区间起始名次;rank_hi:INT:区间结束名次;bundle_k:BIGINT:名次奖励包;tick_s:INT:结算周期秒"),
        ("sx_ar_score", "竞技胜负积分变化", "tier_e:INT:竞技分段;win_n:INT:胜利积分;lose_n:INT:失败扣分;streak_n:INT:连胜加分"),
    ])
    tables += make_specs("装备与制造", "H", [
        ("sx_eq_core", "舰装部位与基础属性", "slot_e:INT:舰装部位;tier_e:INT:舰装品质;atk_n:INT:攻击属性;def_n:INT:防御属性;hero_k:BIGINT:适配舰长键"),
        ("sx_eq_forge", "舰装制造配方与耗时", "equip_k:BIGINT:产出舰装键;parts_s:VARCHAR(240):制造投入串;span_s:INT:制造时长秒;odds_bp:INT:额外产出万分比"),
        ("sx_eq_level", "舰装强化等级与材料", "step_n:INT:强化等级;item_k:BIGINT:强化道具键;need_n:INT:强化材料数;gain_bp:INT:强化效果万分比", {"detail":True}),
    ])
    return tables
