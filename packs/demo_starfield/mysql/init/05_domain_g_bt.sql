-- simulated: true；战斗与结算
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "G", "category": "战斗与结算", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "reward_s", "target_table": "sx_it_core", "target_column": "cfg_k", "encoding": "reward_v1"}]}
CREATE TABLE `sx_bt_rule` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `atk_n` INT NOT NULL COMMENT '基础攻击',
  `def_n` INT NOT NULL COMMENT '基础防御',
  `crit_bp` INT NOT NULL COMMENT '暴击概率万分比',
  `round_n` INT NOT NULL COMMENT '最大回合',
  `frame_ms` INT NOT NULL COMMENT '战斗步长毫秒',
  `hp_n` INT NOT NULL COMMENT '基础耐久',
  `speed_n` INT NOT NULL COMMENT '先手速度',
  `hit_bp` INT NOT NULL COMMENT '基础命中万分比',
  `dodge_bp` INT NOT NULL COMMENT '基础闪避万分比',
  `crit_pm` INT NOT NULL COMMENT '暴击伤害千分比',
  `guard_pm` INT NOT NULL COMMENT '格挡减伤千分比',
  `pen_n` INT NOT NULL COMMENT '穿透',
  `resist_n` INT NOT NULL COMMENT '抗性',
  `rage_n` INT NOT NULL COMMENT '怒气上限',
  `energy_n` INT NOT NULL COMMENT '能量上限',
  `atk_cap` INT NOT NULL COMMENT '攻击叠加上限',
  `def_cap` INT NOT NULL COMMENT '防御叠加上限',
  `heal_pm` INT NOT NULL COMMENT '治疗效率千分比',
  `shield_pm` INT NOT NULL COMMENT '护盾效率千分比',
  `fuel_n` INT NOT NULL COMMENT '战斗燃料',
  `load_n` INT NOT NULL COMMENT '战利品负载',
  `retreat_s` INT NOT NULL COMMENT '撤退等待秒',
  `draw_s` INT NOT NULL COMMENT '平局时限秒',
  `stun_ms` INT NOT NULL COMMENT '眩晕时长毫秒',
  `sync_ms` INT NOT NULL COMMENT '状态同步毫秒',
  `tick_s` INT NOT NULL COMMENT '结算周期秒',
  `wound_bp` INT NOT NULL COMMENT '重伤比例万分比',
  `loss_bp` INT NOT NULL COMMENT '损失比例万分比',
  `loot_bp` INT NOT NULL COMMENT '掠夺比例万分比',
  `morale_n` INT NOT NULL COMMENT '士气基础',
  `combo_n` INT NOT NULL COMMENT '连击上限',
  `target_n` INT NOT NULL COMMENT '目标数量',
  `zone_e` INT NOT NULL COMMENT '战区枚举',
  `lane_e` INT NOT NULL COMMENT '阵形枚举',
  `rule_e` INT NOT NULL COMMENT '冲突策略',
  `on_b` TINYINT NOT NULL COMMENT '规则开关',
  `need_s` VARCHAR(240) NOT NULL COMMENT '生效条件串',
  `reward_s` TEXT NOT NULL COMMENT '结算奖励串',
  `note_s` VARCHAR(160) NOT NULL COMMENT '原创结算说明',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：舰队战斗基础伤害与结算规则';
INSERT INTO `sx_bt_rule` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `atk_n`, `def_n`, `crit_bp`, `round_n`, `frame_ms`, `hp_n`, `speed_n`, `hit_bp`, `dodge_bp`, `crit_pm`, `guard_pm`, `pen_n`, `resist_n`, `rage_n`, `energy_n`, `atk_cap`, `def_cap`, `heal_pm`, `shield_pm`, `fuel_n`, `load_n`, `retreat_s`, `draw_s`, `stun_ms`, `sync_ms`, `tick_s`, `wound_bp`, `loss_bp`, `loot_bp`, `morale_n`, `combo_n`, `target_n`, `zone_e`, `lane_e`, `rule_e`, `on_b`, `need_s`, `reward_s`, `note_s`) VALUES
(1, 61, 'V1.2', 1, 108, 108, 2403, 30, 370, 82, 173, 1444, 1855, 860, 765, 147, 186, 238, 199, 30, 30, 727, 765, 186, 30, 1050, 510, 700, 1140, 1770, 622, 2129, 1718, 69, 160, 160, 2, 3, 19, 1, 'port>=1&step>=1', 'item:1*3|item:12*5', '模拟曙环：舰队战斗基础伤害与结算规则适用第1阶段'),
(2, 62, 'V1.2', 1, 121, 121, 2540, 43, 480, 95, 186, 1581, 1992, 879, 784, 160, 199, 251, 212, 43, 43, 746, 784, 199, 43, 1140, 600, 810, 1250, 1860, 759, 2266, 1855, 82, 173, 173, 5, 7, 43, 1, 'port>=2&step>=2', 'item:2*4|item:13*6', '模拟岚带：舰队战斗基础伤害与结算规则适用第2阶段'),
(3, 63, 'V1.2', 1, 134, 134, 2677, 56, 590, 108, 199, 1718, 2129, 898, 803, 173, 212, 264, 225, 56, 56, 765, 803, 212, 56, 1230, 690, 920, 1360, 1950, 896, 2403, 1992, 95, 186, 186, 8, 11, 67, 1, 'port>=3&step>=3', 'item:3*5|item:14*7', '模拟砾光：舰队战斗基础伤害与结算规则适用第3阶段'),
(4, 64, 'V1.2', 1, 147, 147, 2814, 69, 700, 121, 212, 1855, 2266, 917, 822, 186, 225, 277, 238, 69, 69, 784, 822, 225, 69, 1320, 780, 1030, 1470, 2040, 1033, 2540, 2129, 108, 199, 199, 2, 3, 19, 0, 'port>=4&step>=4', 'item:4*6|item:15*8', '模拟溯星：舰队战斗基础伤害与结算规则适用第4阶段'),
(5, 65, 'V1.2', 1, 160, 160, 2951, 82, 810, 134, 225, 1992, 2403, 936, 841, 199, 238, 290, 251, 82, 82, 803, 841, 238, 82, 1410, 870, 1140, 1580, 2130, 1170, 2677, 2266, 121, 212, 212, 5, 7, 43, 1, 'port>=1&step>=1', 'item:5*7|item:16*9', '模拟幽湾：舰队战斗基础伤害与结算规则适用第1阶段'),
(6, 66, 'V1.2', 1, 173, 173, 3088, 95, 920, 147, 238, 2129, 2540, 955, 860, 212, 251, 303, 264, 95, 95, 822, 860, 251, 95, 1500, 960, 1250, 1690, 2220, 1307, 2814, 2403, 134, 225, 225, 8, 11, 67, 1, 'port>=2&step>=2', 'item:6*8|item:17*10', '模拟赤穹：舰队战斗基础伤害与结算规则适用第2阶段'),
(7, 67, 'V1.2', 1, 186, 186, 3225, 108, 1030, 160, 251, 2266, 2677, 974, 879, 225, 264, 316, 277, 108, 108, 841, 879, 264, 108, 1590, 1050, 1360, 1800, 2310, 1444, 2951, 2540, 147, 238, 238, 2, 3, 19, 1, 'port>=3&step>=3', 'item:7*9|item:18*11', '模拟霜脊：舰队战斗基础伤害与结算规则适用第3阶段'),
(8, 68, 'V1.2', 1, 199, 199, 3362, 121, 1140, 173, 264, 2403, 2814, 993, 898, 238, 277, 329, 290, 121, 121, 860, 898, 277, 121, 1680, 1140, 1470, 1910, 2400, 1581, 3088, 2677, 160, 251, 251, 5, 7, 43, 0, 'port>=4&step>=4', 'item:8*10|item:19*12', '模拟璇门：舰队战斗基础伤害与结算规则适用第4阶段'),
(9, 69, 'V1.2', 1, 212, 212, 3499, 134, 1250, 186, 277, 2540, 2951, 1012, 917, 251, 290, 342, 303, 134, 134, 879, 917, 290, 134, 1770, 1230, 1580, 2020, 2490, 1718, 3225, 2814, 173, 264, 264, 8, 11, 67, 1, 'port>=1&step>=1', 'item:9*11|item:20*13', '模拟雾岬：舰队战斗基础伤害与结算规则适用第1阶段'),
(10, 70, 'V1.2', 1, 225, 225, 3636, 147, 1360, 199, 290, 2677, 3088, 1031, 936, 264, 303, 355, 316, 147, 147, 898, 936, 303, 147, 1860, 1320, 1690, 2130, 2580, 1855, 3362, 2951, 186, 277, 277, 2, 3, 19, 1, 'port>=2&step>=2', 'item:10*12|item:21*14', '模拟弦岸：舰队战斗基础伤害与结算规则适用第2阶段'),
(11, 71, 'V1.2', 1, 238, 238, 3773, 160, 1470, 212, 303, 2814, 3225, 1050, 955, 277, 316, 368, 329, 160, 160, 917, 955, 316, 160, 1950, 1410, 1800, 2240, 2670, 1992, 3499, 3088, 199, 290, 290, 5, 7, 43, 1, 'port>=3&step>=3', 'item:11*13|item:22*15', '模拟昼隙：舰队战斗基础伤害与结算规则适用第3阶段'),
(12, 72, 'V1.2', 1, 251, 251, 3910, 173, 1580, 225, 316, 2951, 3362, 1069, 974, 290, 329, 381, 342, 173, 173, 936, 974, 329, 173, 2040, 1500, 1910, 2350, 2760, 2129, 3636, 3225, 212, 303, 303, 8, 11, 67, 0, 'port>=4&step>=4', 'item:12*14|item:23*16', '模拟浮塔：舰队战斗基础伤害与结算规则适用第4阶段');

-- @table {"simulated": true, "domain": "G", "category": "战斗与结算", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_bt_match` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `atk_e` INT NOT NULL COMMENT '进攻舰种',
  `def_e` INT NOT NULL COMMENT '防御舰种',
  `gain_pm` INT NOT NULL COMMENT '克制千分比',
  `rule_e` INT NOT NULL COMMENT '结算规则',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：舰种克制效果矩阵';
INSERT INTO `sx_bt_match` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `atk_e`, `def_e`, `gain_pm`, `rule_e`) VALUES
(1, 61, 'V1.2', 1, 2, 2, 822, 19),
(2, 62, 'V1.2', 1, 5, 5, 841, 43),
(3, 63, 'V1.2', 1, 8, 8, 860, 67),
(4, 64, 'V1.2', 1, 2, 2, 879, 19),
(5, 65, 'V1.2', 1, 5, 5, 898, 43),
(6, 66, 'V1.2', 1, 8, 8, 917, 67),
(7, 67, 'V1.2', 1, 2, 2, 936, 19),
(8, 68, 'V1.2', 1, 5, 5, 955, 43),
(9, 69, 'V1.2', 1, 8, 8, 974, 67),
(10, 70, 'V1.2', 1, 2, 2, 993, 19),
(11, 71, 'V1.2', 1, 5, 5, 1012, 43),
(12, 72, 'V1.2', 1, 8, 8, 1031, 67);

-- @table {"simulated": true, "domain": "G", "category": "战斗与结算", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_bt_terrain` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `tile_e` INT NOT NULL COMMENT '地形枚举',
  `speed_pm` INT NOT NULL COMMENT '移速千分比',
  `cover_bp` INT NOT NULL COMMENT '掩护万分比',
  `lane_e` INT NOT NULL COMMENT '阵形通道',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：战场地形对阵形影响';
INSERT INTO `sx_bt_terrain` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `tile_e`, `speed_pm`, `cover_bp`, `lane_e`) VALUES
(1, 61, 'V1.2', 1, 2, 936, 211, 3),
(2, 62, 'V1.2', 1, 5, 955, 348, 7),
(3, 63, 'V1.2', 1, 8, 974, 485, 11),
(4, 64, 'V1.2', 1, 2, 993, 622, 3),
(5, 65, 'V1.2', 1, 5, 1012, 759, 7),
(6, 66, 'V1.2', 1, 8, 1031, 896, 11),
(7, 67, 'V1.2', 1, 2, 1050, 1033, 3),
(8, 68, 'V1.2', 1, 5, 1069, 1170, 7),
(9, 69, 'V1.2', 1, 8, 1088, 1307, 11),
(10, 70, 'V1.2', 1, 2, 1107, 1444, 3),
(11, 71, 'V1.2', 1, 5, 1126, 1581, 7),
(12, 72, 'V1.2', 1, 8, 1145, 1718, 11);

-- @table {"simulated": true, "domain": "G", "category": "战斗与结算", "seed_kind": "main", "logical_relations": [{"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "mail_k", "target_table": "sx_sc_mail", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_bt_settle` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `win_e` INT NOT NULL COMMENT '胜负枚举',
  `bundle_k` BIGINT NOT NULL COMMENT '结算奖励包',
  `refund_pm` INT NOT NULL COMMENT '损耗返还千分比',
  `mail_k` BIGINT NOT NULL COMMENT '战报模板键',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：胜负结算及返还策略';
INSERT INTO `sx_bt_settle` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `win_e`, `bundle_k`, `refund_pm`, `mail_k`) VALUES
(1, 61, 'V1.2', 1, 2, 1, 898, 1),
(2, 62, 'V1.2', 1, 5, 2, 917, 2),
(3, 63, 'V1.2', 1, 8, 3, 936, 3),
(4, 64, 'V1.2', 1, 2, 4, 955, 4),
(5, 65, 'V1.2', 1, 5, 5, 974, 5),
(6, 66, 'V1.2', 1, 8, 6, 993, 6),
(7, 67, 'V1.2', 1, 2, 7, 1012, 7),
(8, 68, 'V1.2', 1, 5, 8, 1031, 8),
(9, 69, 'V1.2', 1, 8, 9, 1050, 9),
(10, 70, 'V1.2', 1, 2, 10, 1069, 10),
(11, 71, 'V1.2', 1, 5, 11, 1088, 11),
(12, 72, 'V1.2', 1, 8, 12, 1107, 12);

-- @table {"simulated": true, "domain": "G", "category": "战斗与结算", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_bt_injury` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `wound_bp` INT NOT NULL COMMENT '转伤万分比',
  `cap_n` INT NOT NULL COMMENT '医疗舱容量',
  `heal_s` INT NOT NULL COMMENT '单位治疗秒',
  `fee_n` INT NOT NULL COMMENT '治疗费用',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：战损转伤与医疗容量';
INSERT INTO `sx_bt_injury` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `wound_bp`, `cap_n`, `heal_s`, `fee_n`) VALUES
(1, 61, 'V1.2', 1, 2266, 108, 1320, 56),
(2, 62, 'V1.2', 1, 2403, 121, 1410, 69),
(3, 63, 'V1.2', 1, 2540, 134, 1500, 82),
(4, 64, 'V1.2', 1, 2677, 147, 1590, 95),
(5, 65, 'V1.2', 1, 2814, 160, 1680, 108),
(6, 66, 'V1.2', 1, 2951, 173, 1770, 121),
(7, 67, 'V1.2', 1, 3088, 186, 1860, 134),
(8, 68, 'V1.2', 1, 3225, 199, 1950, 147),
(9, 69, 'V1.2', 1, 3362, 212, 2040, 160),
(10, 70, 'V1.2', 1, 3499, 225, 2130, 173),
(11, 71, 'V1.2', 1, 3636, 238, 2220, 186),
(12, 72, 'V1.2', 1, 3773, 251, 2310, 199);

-- @table {"simulated": true, "domain": "G", "category": "战斗与结算", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_bt_march` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `speed_n` INT NOT NULL COMMENT '航行速度',
  `fuel_n` INT NOT NULL COMMENT '航段燃料消耗',
  `cd_s` INT NOT NULL COMMENT '返航冷却秒',
  `scout_b` TINYINT NOT NULL COMMENT '允许侦察',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：星际行军耗时与返航';
INSERT INTO `sx_bt_march` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `speed_n`, `fuel_n`, `cd_s`, `scout_b`) VALUES
(1, 61, 'V1.2', 1, 147, 160, 960, 1),
(2, 62, 'V1.2', 1, 160, 173, 1050, 1),
(3, 63, 'V1.2', 1, 173, 186, 1140, 1),
(4, 64, 'V1.2', 1, 186, 199, 1230, 0),
(5, 65, 'V1.2', 1, 199, 212, 1320, 1),
(6, 66, 'V1.2', 1, 212, 225, 1410, 1),
(7, 67, 'V1.2', 1, 225, 238, 1500, 1),
(8, 68, 'V1.2', 1, 238, 251, 1590, 0),
(9, 69, 'V1.2', 1, 251, 264, 1680, 1),
(10, 70, 'V1.2', 1, 264, 277, 1770, 1),
(11, 71, 'V1.2', 1, 277, 290, 1860, 1),
(12, 72, 'V1.2', 1, 290, 303, 1950, 0);

-- @table {"simulated": true, "domain": "G", "category": "战斗与结算", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_bt_target` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `priority_n` INT NOT NULL COMMENT '索敌优先级',
  `range_n` INT NOT NULL COMMENT '索敌距离',
  `pick_e` INT NOT NULL COMMENT '选择模式',
  `need_s` VARCHAR(240) NOT NULL COMMENT '可选目标条件串',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：索敌优先级与距离规则';
INSERT INTO `sx_bt_target` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `priority_n`, `range_n`, `pick_e`, `need_s`) VALUES
(1, 61, 'V1.2', 1, 147, 160, 2, 'port>=1&step>=1'),
(2, 62, 'V1.2', 1, 160, 173, 5, 'port>=2&step>=2'),
(3, 63, 'V1.2', 1, 173, 186, 8, 'port>=3&step>=3'),
(4, 64, 'V1.2', 1, 186, 199, 2, 'port>=4&step>=4'),
(5, 65, 'V1.2', 1, 199, 212, 5, 'port>=1&step>=1'),
(6, 66, 'V1.2', 1, 212, 225, 8, 'port>=2&step>=2'),
(7, 67, 'V1.2', 1, 225, 238, 2, 'port>=3&step>=3'),
(8, 68, 'V1.2', 1, 238, 251, 5, 'port>=4&step>=4'),
(9, 69, 'V1.2', 1, 251, 264, 8, 'port>=1&step>=1'),
(10, 70, 'V1.2', 1, 264, 277, 2, 'port>=2&step>=2'),
(11, 71, 'V1.2', 1, 277, 290, 5, 'port>=3&step>=3'),
(12, 72, 'V1.2', 1, 290, 303, 8, 'port>=4&step>=4');

-- @table {"simulated": true, "domain": "G", "category": "战斗与结算", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_bt_shield` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `trigger_bp` INT NOT NULL COMMENT '触发万分比',
  `cap_n` INT NOT NULL COMMENT '吸收上限',
  `span_s` INT NOT NULL COMMENT '护盾持续秒',
  `cd_s` INT NOT NULL COMMENT '再触发冷却秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：护盾触发与吸收上限';
INSERT INTO `sx_bt_shield` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `trigger_bp`, `cap_n`, `span_s`, `cd_s`) VALUES
(1, 61, 'V1.2', 1, 759, 30, 1410, 1680),
(2, 62, 'V1.2', 1, 896, 43, 1500, 1770),
(3, 63, 'V1.2', 1, 1033, 56, 1590, 1860),
(4, 64, 'V1.2', 1, 1170, 69, 1680, 1950),
(5, 65, 'V1.2', 1, 1307, 82, 1770, 2040),
(6, 66, 'V1.2', 1, 1444, 95, 1860, 2130),
(7, 67, 'V1.2', 1, 1581, 108, 1950, 2220),
(8, 68, 'V1.2', 1, 1718, 121, 2040, 2310),
(9, 69, 'V1.2', 1, 1855, 134, 2130, 2400),
(10, 70, 'V1.2', 1, 1992, 147, 2220, 2490),
(11, 71, 'V1.2', 1, 2129, 160, 2310, 2580),
(12, 72, 'V1.2', 1, 2266, 173, 2400, 2670);

-- @table {"simulated": true, "domain": "G", "category": "战斗与结算", "seed_kind": "main", "logical_relations": [{"column": "effect_k", "target_table": "sx_sk_effect", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_bt_aura` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `effect_k` BIGINT NOT NULL COMMENT '效果键',
  `stack_n` INT NOT NULL COMMENT '叠加层数',
  `priority_n` INT NOT NULL COMMENT '结算顺序',
  `gain_pm` INT NOT NULL COMMENT '光环千分比',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：阵形光环叠加与结算顺序';
INSERT INTO `sx_bt_aura` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `effect_k`, `stack_n`, `priority_n`, `gain_pm`) VALUES
(1, 61, 'V1.2', 1, 1, 43, 134, 860),
(2, 62, 'V1.2', 1, 2, 56, 147, 879),
(3, 63, 'V1.2', 1, 3, 69, 160, 898),
(4, 64, 'V1.2', 1, 4, 82, 173, 917),
(5, 65, 'V1.2', 1, 5, 95, 186, 936),
(6, 66, 'V1.2', 1, 6, 108, 199, 955),
(7, 67, 'V1.2', 1, 7, 121, 212, 974),
(8, 68, 'V1.2', 1, 8, 134, 225, 993),
(9, 69, 'V1.2', 1, 9, 147, 238, 1012),
(10, 70, 'V1.2', 1, 10, 160, 251, 1031),
(11, 71, 'V1.2', 1, 11, 173, 264, 1050),
(12, 72, 'V1.2', 1, 12, 186, 277, 1069);
