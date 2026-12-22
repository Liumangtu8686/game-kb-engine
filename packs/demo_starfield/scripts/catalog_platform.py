"""原创全局参数、控制、本地化和示例状态目录。"""
from pack_model import make_specs


def specs() -> list:
    tables = make_specs("通用系统参数", "K", [
        ("sx_sy_clock", "每日重置与统一计时", "span_s:INT:规则周期秒;tick_ms:INT:客户端心跳毫秒;zone_min:INT:时区偏移分钟;reset_s:INT:日内重置偏移秒"),
        ("sx_sy_coin", "货币精度与兑换显示", "coin_e:INT:币种枚举;scale_n:INT:整数精度倍率;cap_n:BIGINT:持有数量上限;ratio_pm:INT:兑换千分比"),
        ("sx_sy_cap", "跨模块容量限制", "lane_e:INT:受控队列;cap_n:INT:可用容量;warn_n:INT:告警门槛;on_b:TINYINT:容量规则开关"),
        ("sx_sy_reset", "不同业务周期的重置规则", "span_s:INT:重置周期秒;offset_s:INT:周期偏移秒;rule_e:INT:重置策略;on_b:TINYINT:启用重置"),
        ("sx_sy_energy", "行动能量恢复与领取", "cap_n:INT:能量上限;tick_s:INT:恢复周期秒;gain_n:INT:恢复数量;fee_n:INT:额外领取消耗"),
        ("sx_sy_move", "跨区迁跃消耗与冷却", "fee_n:INT:跃迁消耗;cd_s:INT:跃迁冷却秒;need_lv:INT:跃迁等级门槛;on_b:TINYINT:允许跃迁"),
        ("sx_sy_stack", "增益冲突与覆盖策略", "effect_k:BIGINT:效果键;stack_n:INT:并存层数;priority_n:INT:覆盖优先级;rule_e:INT:冲突策略"),
        ("sx_sy_err", "业务失败码与重试策略", "code_e:INT:原创失败码;retry_n:INT:可重试次数;wait_ms:INT:重试等待毫秒;body_tid:BIGINT:失败提示文本键"),
    ])
    tables += make_specs("专用扩展控制表", "K", [
        ("sx_ex_gray", "版本灰度人群与比例", "slice_n:INT:灰度分组;ratio_bp:INT:灰度万分比;open_day:INT:开服相对开放日;on_b:TINYINT:灰度开关"),
        ("sx_ex_route", "跨服远征的星域路由", "shard_n:INT:来源分片;dest_n:INT:目标分片;begin_ts:BIGINT:路由生效Unix秒;close_ts:BIGINT:路由结束Unix秒"),
        ("sx_ex_gate", "动态功能门及绝对时间窗口", "on_b:TINYINT:功能开放开关;need_lv:INT:最低星港等级;begin_ts:BIGINT:生效Unix秒;close_ts:BIGINT:失效Unix秒;gate_s:VARCHAR(64):原创功能键"),
    ])
    tables += make_specs("本地化与界面表现", "J", [
        ("sx_txt_locale", "原创中文名称与提示文本键值", "lang_s:VARCHAR(12):语言区域;body_s:VARCHAR(160):原创中文文本;kind_e:INT:文本用途枚举"),
        ("sx_ui_slot", "界面入口排序与显示条件", "rank_n:INT:显示顺序;gate_k:BIGINT:功能门键;need_s:VARCHAR(240):显示条件串;on_b:TINYINT:显示开关"),
        ("sx_ui_hint", "界面数字格式与单位提示", "unit_e:INT:显示单位枚举;scale_n:INT:展示缩放倍率;digits_n:INT:显示小数位;body_tid:BIGINT:单位提示文本键"),
    ])
    tables += make_specs("账号与玩家状态", "K", [
        ("sx_ac_profile", "虚构指挥官当前星港状态样例", "port_lv:INT:星港等级;state_e:INT:账号状态;union_k:BIGINT:星盟规则键;energy_n:INT:行动能量"),
        ("sx_ac_progress", "虚构指挥官任务与引导进度样例", "player_k:BIGINT:虚构指挥官键;quest_k:BIGINT:当前任务键;guide_k:BIGINT:当前引导键;done_n:INT:已完成计数"),
    ])
    tables += make_specs("运行记录与统计", "K", [
        ("sx_op_trace", "虚构礼包发奖操作轨迹样例", "player_k:BIGINT:虚构指挥官键;offer_k:BIGINT:购买礼包键;bundle_k:BIGINT:发奖包键;state_e:INT:处理状态;stamp_ts:BIGINT:事件Unix秒"),
        ("sx_op_rollup", "虚构星区周期采集汇总样例", "sector_k:BIGINT:星区键;span_s:INT:汇总周期秒;gather_n:INT:采集总量;visit_n:INT:参与舰队数;stamp_ts:BIGINT:统计Unix秒"),
    ])
    return tables
