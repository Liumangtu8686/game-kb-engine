-- simulated: true；通用系统参数
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "K", "category": "通用系统参数", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sy_clock` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `span_s` INT NOT NULL COMMENT '规则周期秒',
  `tick_ms` INT NOT NULL COMMENT '客户端心跳毫秒',
  `zone_min` INT NOT NULL COMMENT '时区偏移分钟',
  `reset_s` INT NOT NULL COMMENT '日内重置偏移秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：每日重置与统一计时';
INSERT INTO `sx_sy_clock` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `span_s`, `tick_ms`, `zone_min`, `reset_s`) VALUES
(1, 61, 'V1.2', 1, 9000, 1470, 134, 690),
(2, 62, 'V1.2', 1, 1320, 1580, 147, 780),
(3, 63, 'V1.2', 1, 1410, 1690, 160, 870),
(4, 64, 'V1.2', 1, 1500, 1800, 173, 960),
(5, 65, 'V1.2', 1, 1590, 1910, 186, 1050),
(6, 66, 'V1.2', 1, 1680, 2020, 199, 1140),
(7, 67, 'V1.2', 1, 1770, 2130, 212, 1230),
(8, 68, 'V1.2', 1, 1860, 2240, 225, 1320),
(9, 69, 'V1.2', 1, 1950, 2350, 238, 1410),
(10, 70, 'V1.2', 1, 2040, 2460, 251, 1500),
(11, 71, 'V1.2', 1, 2130, 2570, 264, 1590),
(12, 72, 'V1.2', 1, 2220, 2680, 277, 1680);

-- @table {"simulated": true, "domain": "K", "category": "通用系统参数", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sy_coin` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `coin_e` INT NOT NULL COMMENT '币种枚举',
  `scale_n` INT NOT NULL COMMENT '整数精度倍率',
  `cap_n` BIGINT NOT NULL COMMENT '持有数量上限',
  `ratio_pm` INT NOT NULL COMMENT '兑换千分比',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：货币精度与兑换显示';
INSERT INTO `sx_sy_coin` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `coin_e`, `scale_n`, `cap_n`, `ratio_pm`) VALUES
(1, 61, 'V1.2', 1, 17, 1, 43, 803),
(2, 62, 'V1.2', 1, 29, 1, 56, 822),
(3, 63, 'V1.2', 1, 41, 100, 69, 841),
(4, 64, 'V1.2', 1, 17, 1, 82, 860),
(5, 65, 'V1.2', 1, 29, 1, 95, 879),
(6, 66, 'V1.2', 1, 41, 100, 108, 898),
(7, 67, 'V1.2', 1, 17, 1, 121, 917),
(8, 68, 'V1.2', 1, 29, 1, 134, 936),
(9, 69, 'V1.2', 1, 41, 100, 147, 955),
(10, 70, 'V1.2', 1, 17, 1, 160, 974),
(11, 71, 'V1.2', 1, 29, 1, 173, 993),
(12, 72, 'V1.2', 1, 41, 100, 186, 1012);

-- @table {"simulated": true, "domain": "K", "category": "通用系统参数", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sy_cap` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `lane_e` INT NOT NULL COMMENT '受控队列',
  `cap_n` INT NOT NULL COMMENT '可用容量',
  `warn_n` INT NOT NULL COMMENT '告警门槛',
  `on_b` TINYINT NOT NULL COMMENT '容量规则开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：跨模块容量限制';
INSERT INTO `sx_sy_cap` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `lane_e`, `cap_n`, `warn_n`, `on_b`) VALUES
(1, 61, 'V1.2', 1, 3, 69, 51, 1),
(2, 62, 'V1.2', 1, 7, 82, 61, 1),
(3, 63, 'V1.2', 1, 11, 95, 71, 1),
(4, 64, 'V1.2', 1, 3, 108, 81, 0),
(5, 65, 'V1.2', 1, 7, 121, 90, 1),
(6, 66, 'V1.2', 1, 11, 134, 100, 1),
(7, 67, 'V1.2', 1, 3, 147, 110, 1),
(8, 68, 'V1.2', 1, 7, 160, 120, 0),
(9, 69, 'V1.2', 1, 11, 173, 129, 1),
(10, 70, 'V1.2', 1, 3, 186, 139, 1),
(11, 71, 'V1.2', 1, 7, 199, 149, 1),
(12, 72, 'V1.2', 1, 11, 212, 159, 0);

-- @table {"simulated": true, "domain": "K", "category": "通用系统参数", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sy_reset` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `span_s` INT NOT NULL COMMENT '重置周期秒',
  `offset_s` INT NOT NULL COMMENT '周期偏移秒',
  `rule_e` INT NOT NULL COMMENT '重置策略',
  `on_b` TINYINT NOT NULL COMMENT '启用重置',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：不同业务周期的重置规则';
INSERT INTO `sx_sy_reset` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `span_s`, `offset_s`, `rule_e`, `on_b`) VALUES
(1, 61, 'V1.2', 1, 1770, 1050, 19, 1),
(2, 62, 'V1.2', 1, 1860, 1140, 43, 1),
(3, 63, 'V1.2', 1, 1950, 1230, 67, 1),
(4, 64, 'V1.2', 1, 2040, 1320, 19, 0),
(5, 65, 'V1.2', 1, 2130, 1410, 43, 1),
(6, 66, 'V1.2', 1, 2220, 1500, 67, 1),
(7, 67, 'V1.2', 1, 2310, 1590, 19, 1),
(8, 68, 'V1.2', 1, 2400, 1680, 43, 0),
(9, 69, 'V1.2', 1, 2490, 1770, 67, 1),
(10, 70, 'V1.2', 1, 2580, 1860, 19, 1),
(11, 71, 'V1.2', 1, 2670, 1950, 43, 1),
(12, 72, 'V1.2', 1, 2760, 2040, 67, 0);

-- @table {"simulated": true, "domain": "K", "category": "通用系统参数", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sy_energy` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `cap_n` INT NOT NULL COMMENT '能量上限',
  `tick_s` INT NOT NULL COMMENT '恢复周期秒',
  `gain_n` INT NOT NULL COMMENT '恢复数量',
  `fee_n` INT NOT NULL COMMENT '额外领取消耗',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：行动能量恢复与领取';
INSERT INTO `sx_sy_energy` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `cap_n`, `tick_s`, `gain_n`, `fee_n`) VALUES
(1, 61, 'V1.2', 1, 95, 1230, 160, 43),
(2, 62, 'V1.2', 1, 108, 1320, 173, 56),
(3, 63, 'V1.2', 1, 121, 1410, 186, 69),
(4, 64, 'V1.2', 1, 134, 1500, 199, 82),
(5, 65, 'V1.2', 1, 147, 1590, 212, 95),
(6, 66, 'V1.2', 1, 160, 1680, 225, 108),
(7, 67, 'V1.2', 1, 173, 1770, 238, 121),
(8, 68, 'V1.2', 1, 186, 1860, 251, 134),
(9, 69, 'V1.2', 1, 199, 1950, 264, 147),
(10, 70, 'V1.2', 1, 212, 2040, 277, 160),
(11, 71, 'V1.2', 1, 225, 2130, 290, 173),
(12, 72, 'V1.2', 1, 238, 2220, 303, 186);

-- @table {"simulated": true, "domain": "K", "category": "通用系统参数", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sy_move` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `fee_n` INT NOT NULL COMMENT '跃迁消耗',
  `cd_s` INT NOT NULL COMMENT '跃迁冷却秒',
  `need_lv` INT NOT NULL COMMENT '跃迁等级门槛',
  `on_b` TINYINT NOT NULL COMMENT '允许跃迁',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：跨区迁跃消耗与冷却';
INSERT INTO `sx_sy_move` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `fee_n`, `cd_s`, `need_lv`, `on_b`) VALUES
(1, 61, 'V1.2', 1, 173, 1500, 1, 1),
(2, 62, 'V1.2', 1, 186, 1590, 2, 1),
(3, 63, 'V1.2', 1, 199, 1680, 3, 1),
(4, 64, 'V1.2', 1, 212, 1770, 4, 0),
(5, 65, 'V1.2', 1, 225, 1860, 1, 1),
(6, 66, 'V1.2', 1, 238, 1950, 2, 1),
(7, 67, 'V1.2', 1, 251, 2040, 3, 1),
(8, 68, 'V1.2', 1, 264, 2130, 4, 0),
(9, 69, 'V1.2', 1, 277, 2220, 1, 1),
(10, 70, 'V1.2', 1, 290, 2310, 2, 1),
(11, 71, 'V1.2', 1, 303, 2400, 3, 1),
(12, 72, 'V1.2', 1, 316, 2490, 4, 0);

-- @table {"simulated": true, "domain": "K", "category": "通用系统参数", "seed_kind": "main", "logical_relations": [{"column": "effect_k", "target_table": "sx_sk_effect", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sy_stack` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `effect_k` BIGINT NOT NULL COMMENT '效果键',
  `stack_n` INT NOT NULL COMMENT '并存层数',
  `priority_n` INT NOT NULL COMMENT '覆盖优先级',
  `rule_e` INT NOT NULL COMMENT '冲突策略',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：增益冲突与覆盖策略';
INSERT INTO `sx_sy_stack` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `effect_k`, `stack_n`, `priority_n`, `rule_e`) VALUES
(1, 61, 'V1.2', 1, 1, 199, 69, 19),
(2, 62, 'V1.2', 1, 2, 212, 82, 43),
(3, 63, 'V1.2', 1, 3, 225, 95, 67),
(4, 64, 'V1.2', 1, 4, 238, 108, 19),
(5, 65, 'V1.2', 1, 5, 251, 121, 43),
(6, 66, 'V1.2', 1, 6, 264, 134, 67),
(7, 67, 'V1.2', 1, 7, 277, 147, 19),
(8, 68, 'V1.2', 1, 8, 290, 160, 43),
(9, 69, 'V1.2', 1, 9, 303, 173, 67),
(10, 70, 'V1.2', 1, 10, 316, 186, 19),
(11, 71, 'V1.2', 1, 11, 329, 199, 43),
(12, 72, 'V1.2', 1, 12, 342, 212, 67);

-- @table {"simulated": true, "domain": "K", "category": "通用系统参数", "seed_kind": "main", "logical_relations": [{"column": "body_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sy_err` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `code_e` INT NOT NULL COMMENT '原创失败码',
  `retry_n` INT NOT NULL COMMENT '可重试次数',
  `wait_ms` INT NOT NULL COMMENT '重试等待毫秒',
  `body_tid` BIGINT NOT NULL COMMENT '失败提示文本键',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：业务失败码与重试策略';
INSERT INTO `sx_sy_err` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `code_e`, `retry_n`, `wait_ms`, `body_tid`) VALUES
(1, 61, 'V1.2', 1, 2, 160, 1690, 61),
(2, 62, 'V1.2', 1, 5, 173, 1800, 62),
(3, 63, 'V1.2', 1, 8, 186, 1910, 63),
(4, 64, 'V1.2', 1, 2, 199, 2020, 64),
(5, 65, 'V1.2', 1, 5, 212, 2130, 65),
(6, 66, 'V1.2', 1, 8, 225, 2240, 66),
(7, 67, 'V1.2', 1, 2, 238, 2350, 67),
(8, 68, 'V1.2', 1, 5, 251, 2460, 68),
(9, 69, 'V1.2', 1, 8, 264, 2570, 69),
(10, 70, 'V1.2', 1, 2, 277, 2680, 70),
(11, 71, 'V1.2', 1, 5, 290, 2790, 71),
(12, 72, 'V1.2', 1, 8, 303, 2900, 72);
