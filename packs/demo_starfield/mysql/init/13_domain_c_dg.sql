-- simulated: true；副本与关卡
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "C", "category": "副本与关卡", "seed_kind": "main", "logical_relations": [{"column": "sector_k", "target_table": "sx_mp_sector", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_dg_relic` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `sector_k` BIGINT NOT NULL COMMENT '所在星区键',
  `need_lv` INT NOT NULL COMMENT '星港等级要求',
  `open_day` INT NOT NULL COMMENT '开服后开放日',
  `on_b` TINYINT NOT NULL COMMENT '遗迹入口开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：遗迹章节入口与开放';
INSERT INTO `sx_dg_relic` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `sector_k`, `need_lv`, `open_day`, `on_b`) VALUES
(1, 85, 'V1.2', 1, 1, 1, 1, 1),
(2, 86, 'V1.2', 1, 2, 2, 2, 1),
(3, 87, 'V1.2', 1, 3, 3, 3, 1),
(4, 88, 'V1.2', 1, 4, 4, 4, 0),
(5, 89, 'V1.2', 1, 5, 1, 5, 1),
(6, 90, 'V1.2', 1, 6, 2, 6, 1),
(7, 91, 'V1.2', 1, 7, 3, 7, 1),
(8, 92, 'V1.2', 1, 8, 4, 8, 0),
(9, 93, 'V1.2', 1, 9, 1, 9, 1),
(10, 94, 'V1.2', 1, 10, 2, 10, 1),
(11, 95, 'V1.2', 1, 11, 3, 11, 1),
(12, 96, 'V1.2', 1, 12, 4, 12, 0);

-- @table {"simulated": true, "domain": "C", "category": "副本与关卡", "seed_kind": "detail", "logical_relations": [{"column": "npc_k", "target_table": "sx_mp_npc", "target_column": "cfg_k", "optional_zero": false}, {"column": "pool_k", "target_table": "sx_rw_pool", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "cfg_k", "target_table": "sx_dg_relic", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_dg_wave` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `step_n` INT NOT NULL COMMENT '关卡序号',
  `npc_k` BIGINT NOT NULL COMMENT '敌群配置键',
  `pool_k` BIGINT NOT NULL COMMENT '掉落池键',
  `power_n` INT NOT NULL COMMENT '建议战力',
  PRIMARY KEY (`cfg_k`, `step_n`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：遗迹关卡敌群与奖励';
INSERT INTO `sx_dg_wave` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `step_n`, `npc_k`, `pool_k`, `power_n`) VALUES
(1, 85, 'V1.2', 1, 1, 1, 1, 108),
(2, 86, 'V1.2', 1, 1, 2, 2, 121),
(3, 87, 'V1.2', 1, 1, 3, 3, 134),
(4, 88, 'V1.2', 1, 1, 4, 4, 147),
(5, 89, 'V1.2', 1, 1, 5, 5, 160),
(6, 90, 'V1.2', 1, 1, 6, 6, 173),
(7, 91, 'V1.2', 1, 1, 7, 7, 186),
(8, 92, 'V1.2', 1, 1, 8, 8, 199),
(9, 93, 'V1.2', 1, 1, 9, 9, 212),
(10, 94, 'V1.2', 1, 1, 10, 10, 225),
(11, 95, 'V1.2', 1, 1, 11, 11, 238),
(12, 96, 'V1.2', 1, 1, 12, 12, 251),
(1, 85, 'V1.2', 1, 2, 1, 1, 277),
(2, 86, 'V1.2', 1, 2, 2, 2, 290),
(3, 87, 'V1.2', 1, 2, 3, 3, 303),
(4, 88, 'V1.2', 1, 2, 4, 4, 316),
(5, 89, 'V1.2', 1, 2, 5, 5, 329),
(6, 90, 'V1.2', 1, 2, 6, 6, 342),
(7, 91, 'V1.2', 1, 2, 7, 7, 355),
(8, 92, 'V1.2', 1, 2, 8, 8, 368),
(9, 93, 'V1.2', 1, 2, 9, 9, 381),
(10, 94, 'V1.2', 1, 2, 10, 10, 394),
(11, 95, 'V1.2', 1, 2, 11, 11, 407),
(12, 96, 'V1.2', 1, 2, 12, 12, 420),
(1, 85, 'V1.2', 1, 3, 1, 1, 446),
(2, 86, 'V1.2', 1, 3, 2, 2, 459),
(3, 87, 'V1.2', 1, 3, 3, 3, 472),
(4, 88, 'V1.2', 1, 3, 4, 4, 485),
(5, 89, 'V1.2', 1, 3, 5, 5, 498),
(6, 90, 'V1.2', 1, 3, 6, 6, 511),
(7, 91, 'V1.2', 1, 3, 7, 7, 524),
(8, 92, 'V1.2', 1, 3, 8, 8, 537),
(9, 93, 'V1.2', 1, 3, 9, 9, 550),
(10, 94, 'V1.2', 1, 3, 10, 10, 563),
(11, 95, 'V1.2', 1, 3, 11, 11, 576),
(12, 96, 'V1.2', 1, 3, 12, 12, 589),
(1, 85, 'V1.2', 1, 4, 1, 1, 615),
(2, 86, 'V1.2', 1, 4, 2, 2, 628),
(3, 87, 'V1.2', 1, 4, 3, 3, 641),
(4, 88, 'V1.2', 1, 4, 4, 4, 654),
(5, 89, 'V1.2', 1, 4, 5, 5, 667),
(6, 90, 'V1.2', 1, 4, 6, 6, 680),
(7, 91, 'V1.2', 1, 4, 7, 7, 693),
(8, 92, 'V1.2', 1, 4, 8, 8, 706),
(9, 93, 'V1.2', 1, 4, 9, 9, 719),
(10, 94, 'V1.2', 1, 4, 10, 10, 732),
(11, 95, 'V1.2', 1, 4, 11, 11, 745),
(12, 96, 'V1.2', 1, 4, 12, 12, 758);

-- @table {"simulated": true, "domain": "C", "category": "副本与关卡", "seed_kind": "main", "logical_relations": [{"column": "relic_k", "target_table": "sx_dg_relic", "target_column": "cfg_k", "optional_zero": false}, {"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_dg_star` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `relic_k` BIGINT NOT NULL COMMENT '遗迹键',
  `star_n` INT NOT NULL COMMENT '星级条件',
  `round_n` INT NOT NULL COMMENT '允许战斗回合',
  `bundle_k` BIGINT NOT NULL COMMENT '达成奖励包',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：遗迹星级达成条件';
INSERT INTO `sx_dg_star` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `relic_k`, `star_n`, `round_n`, `bundle_k`) VALUES
(1, 85, 'V1.2', 1, 1, 30, 134, 1),
(2, 86, 'V1.2', 1, 2, 43, 147, 2),
(3, 87, 'V1.2', 1, 3, 56, 160, 3),
(4, 88, 'V1.2', 1, 4, 69, 173, 4),
(5, 89, 'V1.2', 1, 5, 82, 186, 5),
(6, 90, 'V1.2', 1, 6, 95, 199, 6),
(7, 91, 'V1.2', 1, 7, 108, 212, 7),
(8, 92, 'V1.2', 1, 8, 121, 225, 8),
(9, 93, 'V1.2', 1, 9, 134, 238, 9),
(10, 94, 'V1.2', 1, 10, 147, 251, 10),
(11, 95, 'V1.2', 1, 11, 160, 264, 11),
(12, 96, 'V1.2', 1, 12, 173, 277, 12);

-- @table {"simulated": true, "domain": "C", "category": "副本与关卡", "seed_kind": "main", "logical_relations": [{"column": "relic_k", "target_table": "sx_dg_relic", "target_column": "cfg_k", "optional_zero": false}, {"column": "item_k", "target_table": "sx_it_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_dg_sweep` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `relic_k` BIGINT NOT NULL COMMENT '遗迹键',
  `item_k` BIGINT NOT NULL COMMENT '扫荡消耗道具',
  `need_n` INT NOT NULL COMMENT '单次消耗',
  `lim_n` INT NOT NULL COMMENT '扫荡日上限',
  `cd_s` INT NOT NULL COMMENT '扫荡冷却秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：遗迹扫荡消耗与次数';
INSERT INTO `sx_dg_sweep` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `relic_k`, `item_k`, `need_n`, `lim_n`, `cd_s`) VALUES
(1, 85, 'V1.2', 1, 1, 1, 134, 69, 690),
(2, 86, 'V1.2', 1, 2, 6, 147, 82, 780),
(3, 87, 'V1.2', 1, 3, 11, 160, 95, 870),
(4, 88, 'V1.2', 1, 4, 16, 173, 108, 960),
(5, 89, 'V1.2', 1, 5, 21, 186, 121, 1050),
(6, 90, 'V1.2', 1, 6, 26, 199, 134, 1140),
(7, 91, 'V1.2', 1, 7, 31, 212, 147, 1230),
(8, 92, 'V1.2', 1, 8, 36, 225, 160, 1320),
(9, 93, 'V1.2', 1, 9, 41, 238, 173, 1410),
(10, 94, 'V1.2', 1, 10, 46, 251, 186, 1500),
(11, 95, 'V1.2', 1, 11, 3, 264, 199, 1590),
(12, 96, 'V1.2', 1, 12, 8, 277, 212, 1680);
