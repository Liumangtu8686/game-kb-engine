"""原创星图、赛季、遗迹、任务和星盟通知目录。"""
from pack_model import make_specs


def specs() -> list:
    tables = make_specs("地图与资源采集", "C", [
        ("sx_mp_sector", "星区规模与航线开放", "radius_n:INT:星区半径;unlock_n:INT:星港等级门槛;route_k:BIGINT:跨区路由键;on_b:TINYINT:星区开关"),
        ("sx_mp_node", "资源节点容量与刷新", "sector_k:BIGINT:所属星区键;yield_n:INT:单周期资源产量;cap_n:INT:节点资源容量;rf_s:INT:节点刷新秒"),
        ("sx_mp_gather", "采集队列负载与速度", "node_k:BIGINT:资源节点键;speed_n:INT:单位周期采集量;load_n:INT:舰队负载;tick_s:INT:采集周期秒"),
        ("sx_mp_npc", "野外守军强度与战利品", "sector_k:BIGINT:星区键;atk_n:INT:守军攻击;hp_n:INT:守军耐久;pool_k:BIGINT:掉落池键"),
        ("sx_mp_boss", "世界首领刷新与协作入口", "sector_k:BIGINT:首领星区;rf_s:INT:首领刷新秒;hp_n:BIGINT:首领耐久;bundle_k:BIGINT:参与奖励包;on_b:TINYINT:世界首领开关"),
        ("sx_mp_probe", "星图侦察冷却与情报时效", "sector_k:BIGINT:目标星区键;cd_s:INT:侦察冷却秒;ttl_s:INT:情报有效秒;fee_n:INT:侦察消耗"),
        ("sx_mp_weather", "星区环境周期与效果", "sector_k:BIGINT:星区键;span_s:INT:环境持续秒;effect_k:BIGINT:环境效果键;speed_pm:INT:航行速度千分比"),
    ])
    tables += make_specs("活动与赛季", "E", [
        ("sx_ev_season", "跨服远征赛季绝对时间窗口", "begin_ts:BIGINT:开始Unix秒;close_ts:BIGINT:结束Unix秒;route_k:BIGINT:跨服路由键;on_b:TINYINT:赛季开关"),
        ("sx_ev_stage", "赛季阶段目标与相对窗口", "season_k:BIGINT:赛季键;open_day:INT:开服后开放日;span_s:INT:阶段持续秒;goal_n:INT:阶段目标"),
        ("sx_ev_milestone", "赛季里程碑积分奖励", "season_k:BIGINT:赛季键;need_n:INT:积分门槛;bundle_k:BIGINT:里程碑奖励包;on_b:TINYINT:里程碑开关"),
        ("sx_ev_checkin", "签到补给与补签消耗", "day_n:INT:签到序号;bundle_k:BIGINT:签到奖励包;fee_n:INT:补签消耗;lim_n:INT:补签次数上限"),
        ("sx_ev_donate", "星盟协作活动捐献目标", "union_k:BIGINT:星盟规则键;item_k:BIGINT:捐献道具键;need_n:INT:捐献目标;bundle_k:BIGINT:完成奖励包"),
        ("sx_ev_track", "赛季轨道等级奖励明细", "step_n:INT:轨道等级;xp_n:INT:升级积分;free_k:BIGINT:免费轨道奖励包;paid_k:BIGINT:付费轨道奖励包", {"detail":True}),
    ])
    tables += make_specs("任务与新手引导", "I", [
        ("sx_qt_core", "远征任务条件与奖励", "need_s:VARCHAR(240):任务条件串;bundle_k:BIGINT:完成奖励包;prior_k:BIGINT:前置任务键;on_b:TINYINT:任务开关"),
        ("sx_qt_daily", "日常任务轮换与活跃", "quest_k:BIGINT:任务键;rf_s:INT:轮换周期秒;active_n:INT:活跃点数;lim_n:INT:每日计数上限"),
        ("sx_qt_achv", "成就链累积统计目标", "quest_k:BIGINT:前置任务键;need_n:INT:累积目标;bundle_k:BIGINT:成就奖励包;track_e:INT:统计类别"),
        ("sx_qt_guide", "引导触发条件与中断恢复", "step_n:INT:引导步骤;need_s:VARCHAR(240):步骤触发条件串;resume_b:TINYINT:允许恢复;next_k:BIGINT:后继引导键"),
    ])
    tables += make_specs("副本与关卡", "C", [
        ("sx_dg_relic", "遗迹章节入口与开放", "sector_k:BIGINT:所在星区键;need_lv:INT:星港等级要求;open_day:INT:开服后开放日;on_b:TINYINT:遗迹入口开关"),
        ("sx_dg_wave", "遗迹关卡敌群与奖励", "step_n:INT:关卡序号;npc_k:BIGINT:敌群配置键;pool_k:BIGINT:掉落池键;power_n:INT:建议战力", {"detail":True}),
        ("sx_dg_star", "遗迹星级达成条件", "relic_k:BIGINT:遗迹键;star_n:INT:星级条件;round_n:INT:允许战斗回合;bundle_k:BIGINT:达成奖励包"),
        ("sx_dg_sweep", "遗迹扫荡消耗与次数", "relic_k:BIGINT:遗迹键;item_k:BIGINT:扫荡消耗道具;need_n:INT:单次消耗;lim_n:INT:扫荡日上限;cd_s:INT:扫荡冷却秒"),
    ])
    tables += make_specs("邮件与社交通知", "F", [
        ("sx_sc_union", "星盟基础等级与成员容量", "mem_n:INT:星盟成员数量上限;need_n:INT:建盟资源消耗;join_lv:INT:入盟星港等级;cd_s:INT:退盟冷却秒"),
        ("sx_sc_rank", "星盟职位权限与人数", "union_k:BIGINT:星盟规则键;role_e:INT:职位枚举;cap_n:INT:职位人数上限;rights_s:VARCHAR(240):权限分隔串"),
        ("sx_sc_mail", "系统邮件模板与附件寿命", "body_tid:BIGINT:邮件正文文本键;bundle_k:BIGINT:附件奖励包;ttl_s:INT:邮件保留秒;claim_b:TINYINT:允许领取附件"),
        ("sx_sc_channel", "聊天频道公告与发言门槛", "lane_e:INT:频道类别;need_lv:INT:发言等级;cd_s:INT:发言冷却秒;mail_k:BIGINT:通知模板键;on_b:TINYINT:频道开关"),
    ])
    return tables
