"""原创商业化、道具与城建研究目录。"""
from pack_model import make_specs


def specs() -> list:
    tables = make_specs("商业化/礼包与商城", "A", [
        ("sx_cm_offer", "星港直售礼包定价与所属奖励包", "fen_n:INT:售价分;bundle_k:BIGINT:奖励包键;coin_e:INT:支付币种枚举;on_b:TINYINT:上架开关"),
        ("sx_cm_shelf", "货架轮换与展示容量", "rf_s:INT:轮换间隔秒;slot_n:INT:展示格数;offer_k:BIGINT:直售礼包键;on_b:TINYINT:货架开关", {"relations":{"offer_k":"sx_cm_offer.cfg_k"}}),
        ("sx_cm_quota", "直售礼包分周期购买配额", "offer_k:BIGINT:直售礼包键;lim_n:INT:单周期限购次数;span_s:INT:购买周期秒;rule_e:INT:重置方式", {"relations":{"offer_k":"sx_cm_offer.cfg_k"}}),
        ("sx_cm_chain", "递进礼包阶段解锁", "offer_k:BIGINT:直售礼包键;prior_k:BIGINT:上一阶段礼包键;unlock_n:INT:解锁购买进度;bundle_k:BIGINT:阶段奖励包"),
        ("sx_cm_sub", "订阅权益持续时长与每日领取", "span_s:INT:订阅持续秒;daily_k:BIGINT:每日奖励包;fen_n:INT:订阅价格分;lim_n:INT:同时生效上限"),
        ("sx_cm_pass", "赛季付费轨道解锁", "season_k:BIGINT:赛季键;fen_n:INT:轨道解锁价格分;track_n:INT:轨道标记;tier_e:INT:付费档位"),
        ("sx_cm_coupon", "折扣券适用商品与门槛", "offer_k:BIGINT:适用礼包键;cut_fen:INT:抵扣金额分;floor_fen:INT:最低订单分;ttl_s:INT:领取有效秒"),
        ("sx_cm_vip", "航商特权等级与积分门槛", "step_n:INT:特权等级;need_n:INT:所需累计积分;rf_s:INT:权益刷新秒;bundle_k:BIGINT:等级奖励包", {"detail":True}),
        ("sx_cm_vipfx", "特权等级功能效果", "vip_k:BIGINT:特权规则键;effect_k:BIGINT:效果键;gain_pm:INT:效果千分比;on_b:TINYINT:效果开关"),
        ("sx_cm_intro", "新航线首购赠礼", "offer_k:BIGINT:首购礼包键;gift_k:BIGINT:赠礼奖励包;days_n:INT:发放天数;on_b:TINYINT:首购开关"),
        ("sx_cm_bartr", "星盟商会兑换门槛", "item_k:BIGINT:兑换道具键;need_n:INT:兑换所需代币;lim_n:INT:兑换限额;union_lv:INT:星盟等级门槛"),
        ("sx_cm_refund", "未投递订单的补发规则", "offer_k:BIGINT:礼包键;wait_s:INT:补发等待秒;retry_n:INT:最大补发尝试数;mail_k:BIGINT:通知模板键"),
    ])
    tables += make_specs("道具与奖励", "J", [
        ("sx_it_core", "道具基础分类与堆叠", "tier_e:INT:道具品质;stack_n:INT:堆叠容量;use_e:INT:使用类别;ttl_s:INT:使用有效期秒"),
        ("sx_it_cost", "动作消耗道具明细", "step_n:INT:消耗序号;item_k:BIGINT:消耗道具键;need_n:INT:消耗数量;action_e:INT:动作枚举", {"detail":True}),
        ("sx_rw_bundle", "奖励包投递策略", "mail_k:BIGINT:邮件模板键;ttl_s:INT:领取有效秒;merge_b:TINYINT:允许合并投递;rule_e:INT:投递规则"),
        ("sx_rw_line", "奖励包内逐项道具明细", "step_n:INT:明细序号;item_k:BIGINT:奖励道具键;qty_n:INT:发放数量;bind_b:TINYINT:绑定开关", {"detail":True}),
        ("sx_rw_pool", "概率掉落池的单次抽取参数", "odds_bp:INT:成功概率万分比;bundle_k:BIGINT:成功奖励包;pity_n:INT:保底抽取次数;roll_n:INT:抽取次数"),
        ("sx_rw_weight", "掉落池候选物与相对权重", "step_n:INT:候选序号;item_k:BIGINT:候选道具键;weight_n:INT:相对权重非概率;qty_n:INT:掉落数量", {"detail":True}),
        ("sx_it_recipe", "道具合成配方与条件串", "out_k:BIGINT:产出道具键;parts_s:VARCHAR(240):投入串格式道具键乘数量;need_s:VARCHAR(240):前置条件串;fee_n:INT:合成代币消耗"),
        ("sx_it_speed", "加速道具的适用队列", "item_k:BIGINT:加速道具键;cut_s:INT:削减时长秒;lane_e:INT:适用队列;spill_b:TINYINT:溢出返还开关"),
        ("sx_it_scrap", "道具分解回收规则", "item_k:BIGINT:投入道具键;bundle_k:BIGINT:回收奖励包;fee_n:INT:分解费用;min_n:INT:最小分解数量"),
    ])
    tables += make_specs("城建与生产队列", "B", [
        ("sx_ct_site", "星港设施基础与地块占用", "tile_n:INT:占用格数;cap_n:INT:同类数量上限;need_s:VARCHAR(240):解锁条件串;on_b:TINYINT:建造开关"),
        ("sx_ct_level", "设施等级成长与建造代价", "step_n:INT:设施等级;need_n:INT:升级资源消耗;span_s:INT:升级耗时秒;yield_n:INT:基础产量", {"detail":True}),
        ("sx_ct_lane", "生产与建造队列容量", "lane_e:INT:队列类型;cap_n:INT:排队容量;unlock_n:INT:开放星港等级;pause_b:TINYINT:可暂停开关"),
        ("sx_ct_output", "设施资源产出周期", "site_k:BIGINT:设施键;item_k:BIGINT:产出道具键;yield_n:INT:周期产量;tick_s:INT:产出周期秒"),
        ("sx_ct_prereq", "设施升级的逻辑前置", "site_k:BIGINT:目标设施键;prior_k:BIGINT:依赖设施键;need_lv:INT:前置等级;rule_e:INT:前置组合逻辑"),
        ("sx_ct_repair", "受损设施修复资源与等待", "site_k:BIGINT:设施键;fee_n:INT:修复资源;cd_s:INT:修复冷却秒;ratio_pm:INT:恢复耐久千分比"),
    ])
    tables += make_specs("科技与研究", "B", [
        ("sx_rs_person", "个人研究分支与解锁", "prior_k:BIGINT:前置研究键;need_lv:INT:前置等级;span_s:INT:基础研究秒;need_s:VARCHAR(240):额外条件串"),
        ("sx_rs_union", "星盟研究捐献消耗系数", "fee_pm:INT:科研消耗千分比系数;don_n:INT:单次捐献资源;cap_n:INT:每日捐献上限;cd_s:INT:捐献冷却秒"),
        ("sx_rs_level", "个人与星盟科研等级效果", "step_n:INT:研究等级;need_n:INT:升级研究点;gain_bp:INT:效果万分比;effect_k:BIGINT:成长效果键", {"detail":True}),
    ])
    return tables
