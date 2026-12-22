-- simulated: true；账号与玩家状态
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "K", "category": "账号与玩家状态", "seed_kind": "main", "logical_relations": [{"column": "union_k", "target_table": "sx_sc_union", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ac_profile` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `port_lv` INT NOT NULL COMMENT '星港等级',
  `state_e` INT NOT NULL COMMENT '账号状态',
  `union_k` BIGINT NOT NULL COMMENT '星盟规则键',
  `energy_n` INT NOT NULL COMMENT '行动能量',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：虚构指挥官当前星港状态样例';
INSERT INTO `sx_ac_profile` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `port_lv`, `state_e`, `union_k`, `energy_n`) VALUES
(1, 61, 'V1.2', 1, 1, 11, 1, 56),
(2, 62, 'V1.2', 1, 2, 23, 2, 69),
(3, 63, 'V1.2', 1, 3, 37, 3, 82),
(4, 64, 'V1.2', 1, 4, 11, 4, 95),
(5, 65, 'V1.2', 1, 1, 23, 5, 108),
(6, 66, 'V1.2', 1, 2, 37, 6, 121),
(7, 67, 'V1.2', 1, 3, 11, 7, 134),
(8, 68, 'V1.2', 1, 4, 23, 8, 147),
(9, 69, 'V1.2', 1, 1, 37, 9, 160),
(10, 70, 'V1.2', 1, 2, 11, 10, 173),
(11, 71, 'V1.2', 1, 3, 23, 11, 186),
(12, 72, 'V1.2', 1, 4, 37, 12, 199);

-- @table {"simulated": true, "domain": "K", "category": "账号与玩家状态", "seed_kind": "main", "logical_relations": [{"column": "player_k", "target_table": "sx_ac_profile", "target_column": "cfg_k", "optional_zero": false}, {"column": "quest_k", "target_table": "sx_qt_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "guide_k", "target_table": "sx_qt_guide", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ac_progress` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `player_k` BIGINT NOT NULL COMMENT '虚构指挥官键',
  `quest_k` BIGINT NOT NULL COMMENT '当前任务键',
  `guide_k` BIGINT NOT NULL COMMENT '当前引导键',
  `done_n` INT NOT NULL COMMENT '已完成计数',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：虚构指挥官任务与引导进度样例';
INSERT INTO `sx_ac_progress` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `player_k`, `quest_k`, `guide_k`, `done_n`) VALUES
(1, 61, 'V1.2', 1, 1, 1, 1, 134),
(2, 62, 'V1.2', 1, 2, 2, 2, 147),
(3, 63, 'V1.2', 1, 3, 3, 3, 160),
(4, 64, 'V1.2', 1, 4, 4, 4, 173),
(5, 65, 'V1.2', 1, 5, 5, 5, 186),
(6, 66, 'V1.2', 1, 6, 6, 6, 199),
(7, 67, 'V1.2', 1, 7, 7, 7, 212),
(8, 68, 'V1.2', 1, 8, 8, 8, 225),
(9, 69, 'V1.2', 1, 9, 9, 9, 238),
(10, 70, 'V1.2', 1, 10, 10, 10, 251),
(11, 71, 'V1.2', 1, 11, 11, 11, 264),
(12, 72, 'V1.2', 1, 12, 12, 12, 277);
