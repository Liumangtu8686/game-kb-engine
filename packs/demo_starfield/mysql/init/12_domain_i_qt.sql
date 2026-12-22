-- simulated: true；任务与新手引导
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "I", "category": "任务与新手引导", "seed_kind": "main", "logical_relations": [{"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "prior_k", "target_table": "sx_qt_core", "target_column": "cfg_k", "optional_zero": true}]}
CREATE TABLE `sx_qt_core` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `need_s` VARCHAR(240) NOT NULL COMMENT '任务条件串',
  `bundle_k` BIGINT NOT NULL COMMENT '完成奖励包',
  `prior_k` BIGINT NOT NULL COMMENT '前置任务键',
  `on_b` TINYINT NOT NULL COMMENT '任务开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：远征任务条件与奖励';
INSERT INTO `sx_qt_core` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `need_s`, `bundle_k`, `prior_k`, `on_b`) VALUES
(1, 61, 'V1.2', 1, 'port>=1&step>=1', 1, 0, 1),
(2, 62, 'V1.2', 1, 'port>=2&step>=2', 2, 1, 1),
(3, 63, 'V1.2', 1, 'port>=3&step>=3', 3, 2, 1),
(4, 64, 'V1.2', 1, 'port>=4&step>=4', 4, 3, 0),
(5, 65, 'V1.2', 1, 'port>=1&step>=1', 5, 4, 1),
(6, 66, 'V1.2', 1, 'port>=2&step>=2', 6, 5, 1),
(7, 67, 'V1.2', 1, 'port>=3&step>=3', 7, 6, 1),
(8, 68, 'V1.2', 1, 'port>=4&step>=4', 8, 7, 0),
(9, 69, 'V1.2', 1, 'port>=1&step>=1', 9, 8, 1),
(10, 70, 'V1.2', 1, 'port>=2&step>=2', 10, 9, 1),
(11, 71, 'V1.2', 1, 'port>=3&step>=3', 11, 10, 1),
(12, 72, 'V1.2', 1, 'port>=4&step>=4', 12, 11, 0);

-- @table {"simulated": true, "domain": "I", "category": "任务与新手引导", "seed_kind": "main", "logical_relations": [{"column": "quest_k", "target_table": "sx_qt_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_qt_daily` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `quest_k` BIGINT NOT NULL COMMENT '任务键',
  `rf_s` INT NOT NULL COMMENT '轮换周期秒',
  `active_n` INT NOT NULL COMMENT '活跃点数',
  `lim_n` INT NOT NULL COMMENT '每日计数上限',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：日常任务轮换与活跃';
INSERT INTO `sx_qt_daily` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `quest_k`, `rf_s`, `active_n`, `lim_n`) VALUES
(1, 61, 'V1.2', 1, 1, 1500, 69, 186),
(2, 62, 'V1.2', 1, 2, 1590, 82, 199),
(3, 63, 'V1.2', 1, 3, 1680, 95, 212),
(4, 64, 'V1.2', 1, 4, 1770, 108, 225),
(5, 65, 'V1.2', 1, 5, 1860, 121, 238),
(6, 66, 'V1.2', 1, 6, 1950, 134, 251),
(7, 67, 'V1.2', 1, 7, 2040, 147, 264),
(8, 68, 'V1.2', 1, 8, 2130, 160, 277),
(9, 69, 'V1.2', 1, 9, 2220, 173, 290),
(10, 70, 'V1.2', 1, 10, 2310, 186, 303),
(11, 71, 'V1.2', 1, 11, 2400, 199, 316),
(12, 72, 'V1.2', 1, 12, 2490, 212, 329);

-- @table {"simulated": true, "domain": "I", "category": "任务与新手引导", "seed_kind": "main", "logical_relations": [{"column": "quest_k", "target_table": "sx_qt_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_qt_achv` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `quest_k` BIGINT NOT NULL COMMENT '前置任务键',
  `need_n` INT NOT NULL COMMENT '累积目标',
  `bundle_k` BIGINT NOT NULL COMMENT '成就奖励包',
  `track_e` INT NOT NULL COMMENT '统计类别',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：成就链累积统计目标';
INSERT INTO `sx_qt_achv` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `quest_k`, `need_n`, `bundle_k`, `track_e`) VALUES
(1, 61, 'V1.2', 1, 1, 108, 1, 2),
(2, 62, 'V1.2', 1, 2, 121, 2, 5),
(3, 63, 'V1.2', 1, 3, 134, 3, 8),
(4, 64, 'V1.2', 1, 4, 147, 4, 2),
(5, 65, 'V1.2', 1, 5, 160, 5, 5),
(6, 66, 'V1.2', 1, 6, 173, 6, 8),
(7, 67, 'V1.2', 1, 7, 186, 7, 2),
(8, 68, 'V1.2', 1, 8, 199, 8, 5),
(9, 69, 'V1.2', 1, 9, 212, 9, 8),
(10, 70, 'V1.2', 1, 10, 225, 10, 2),
(11, 71, 'V1.2', 1, 11, 238, 11, 5),
(12, 72, 'V1.2', 1, 12, 251, 12, 8);

-- @table {"simulated": true, "domain": "I", "category": "任务与新手引导", "seed_kind": "main", "logical_relations": [{"column": "next_k", "target_table": "sx_qt_guide", "target_column": "cfg_k", "optional_zero": true}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_qt_guide` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `step_n` INT NOT NULL COMMENT '引导步骤',
  `need_s` VARCHAR(240) NOT NULL COMMENT '步骤触发条件串',
  `resume_b` TINYINT NOT NULL COMMENT '允许恢复',
  `next_k` BIGINT NOT NULL COMMENT '后继引导键',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：引导触发条件与中断恢复';
INSERT INTO `sx_qt_guide` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `step_n`, `need_s`, `resume_b`, `next_k`) VALUES
(1, 61, 'V1.2', 1, 3, 'port>=1&step>=1', 1, 2),
(2, 62, 'V1.2', 1, 6, 'port>=2&step>=2', 1, 3),
(3, 63, 'V1.2', 1, 9, 'port>=3&step>=3', 1, 4),
(4, 64, 'V1.2', 1, 12, 'port>=4&step>=4', 0, 5),
(5, 65, 'V1.2', 1, 15, 'port>=1&step>=1', 1, 6),
(6, 66, 'V1.2', 1, 18, 'port>=2&step>=2', 1, 7),
(7, 67, 'V1.2', 1, 21, 'port>=3&step>=3', 1, 8),
(8, 68, 'V1.2', 1, 24, 'port>=4&step>=4', 0, 9),
(9, 69, 'V1.2', 1, 27, 'port>=1&step>=1', 1, 10),
(10, 70, 'V1.2', 1, 30, 'port>=2&step>=2', 1, 11),
(11, 71, 'V1.2', 1, 33, 'port>=3&step>=3', 1, 12),
(12, 72, 'V1.2', 1, 36, 'port>=4&step>=4', 0, 0);
