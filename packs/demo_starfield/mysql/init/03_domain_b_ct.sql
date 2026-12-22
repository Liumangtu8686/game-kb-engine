-- simulated: true；城建与生产队列
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "B", "category": "城建与生产队列", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ct_site` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `tile_n` INT NOT NULL COMMENT '占用格数',
  `cap_n` INT NOT NULL COMMENT '同类数量上限',
  `need_s` VARCHAR(240) NOT NULL COMMENT '解锁条件串',
  `on_b` TINYINT NOT NULL COMMENT '建造开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：星港设施基础与地块占用';
INSERT INTO `sx_ct_site` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `tile_n`, `cap_n`, `need_s`, `on_b`) VALUES
(1, 61, 'V1.2', 1, 186, 147, 'port>=1&step>=1', 1),
(2, 62, 'V1.2', 1, 199, 160, 'port>=2&step>=2', 1),
(3, 63, 'V1.2', 1, 212, 173, 'port>=3&step>=3', 1),
(4, 64, 'V1.2', 1, 225, 186, 'port>=4&step>=4', 0),
(5, 65, 'V1.2', 1, 238, 199, 'port>=1&step>=1', 1),
(6, 66, 'V1.2', 1, 251, 212, 'port>=2&step>=2', 1),
(7, 67, 'V1.2', 1, 264, 225, 'port>=3&step>=3', 1),
(8, 68, 'V1.2', 1, 277, 238, 'port>=4&step>=4', 0),
(9, 69, 'V1.2', 1, 290, 251, 'port>=1&step>=1', 1),
(10, 70, 'V1.2', 1, 303, 264, 'port>=2&step>=2', 1),
(11, 71, 'V1.2', 1, 316, 277, 'port>=3&step>=3', 1),
(12, 72, 'V1.2', 1, 329, 290, 'port>=4&step>=4', 0);

-- @table {"simulated": true, "domain": "B", "category": "城建与生产队列", "seed_kind": "detail", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "cfg_k", "target_table": "sx_ct_site", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ct_level` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `step_n` INT NOT NULL COMMENT '设施等级',
  `need_n` INT NOT NULL COMMENT '升级资源消耗',
  `span_s` INT NOT NULL COMMENT '升级耗时秒',
  `yield_n` INT NOT NULL COMMENT '基础产量',
  PRIMARY KEY (`cfg_k`, `step_n`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：设施等级成长与建造代价';
INSERT INTO `sx_ct_level` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `step_n`, `need_n`, `span_s`, `yield_n`) VALUES
(1, 61, 'V1.2', 1, 1, 134, 420, 186),
(2, 62, 'V1.2', 1, 1, 147, 510, 199),
(3, 63, 'V1.2', 1, 1, 160, 600, 212),
(4, 64, 'V1.2', 1, 1, 173, 690, 225),
(5, 65, 'V1.2', 1, 1, 186, 780, 238),
(6, 66, 'V1.2', 1, 1, 199, 870, 251),
(7, 67, 'V1.2', 1, 1, 212, 960, 264),
(8, 68, 'V1.2', 1, 1, 225, 1050, 277),
(9, 69, 'V1.2', 1, 1, 238, 1140, 290),
(10, 70, 'V1.2', 1, 1, 251, 1230, 303),
(11, 71, 'V1.2', 1, 1, 264, 1320, 316),
(12, 72, 'V1.2', 1, 1, 277, 1410, 329),
(1, 61, 'V1.2', 1, 2, 303, 1500, 355),
(2, 62, 'V1.2', 1, 2, 316, 1590, 368),
(3, 63, 'V1.2', 1, 2, 329, 1680, 381),
(4, 64, 'V1.2', 1, 2, 342, 1770, 394),
(5, 65, 'V1.2', 1, 2, 355, 1860, 407),
(6, 66, 'V1.2', 1, 2, 368, 1950, 420),
(7, 67, 'V1.2', 1, 2, 381, 2040, 433),
(8, 68, 'V1.2', 1, 2, 394, 2130, 446),
(9, 69, 'V1.2', 1, 2, 407, 2220, 459),
(10, 70, 'V1.2', 1, 2, 420, 2310, 472),
(11, 71, 'V1.2', 1, 2, 433, 2400, 485),
(12, 72, 'V1.2', 1, 2, 446, 2490, 498),
(1, 61, 'V1.2', 1, 3, 472, 2580, 524),
(2, 62, 'V1.2', 1, 3, 485, 2670, 537),
(3, 63, 'V1.2', 1, 3, 498, 2760, 550),
(4, 64, 'V1.2', 1, 3, 511, 2850, 563),
(5, 65, 'V1.2', 1, 3, 524, 2940, 576),
(6, 66, 'V1.2', 1, 3, 537, 3030, 589),
(7, 67, 'V1.2', 1, 3, 550, 3120, 602),
(8, 68, 'V1.2', 1, 3, 563, 3210, 615),
(9, 69, 'V1.2', 1, 3, 576, 3300, 628),
(10, 70, 'V1.2', 1, 3, 589, 3390, 641),
(11, 71, 'V1.2', 1, 3, 602, 3480, 654),
(12, 72, 'V1.2', 1, 3, 615, 3570, 667),
(1, 61, 'V1.2', 1, 4, 641, 3660, 693),
(2, 62, 'V1.2', 1, 4, 654, 3750, 706),
(3, 63, 'V1.2', 1, 4, 667, 3840, 719),
(4, 64, 'V1.2', 1, 4, 680, 3930, 732),
(5, 65, 'V1.2', 1, 4, 693, 4020, 745),
(6, 66, 'V1.2', 1, 4, 706, 4110, 758),
(7, 67, 'V1.2', 1, 4, 719, 4200, 771),
(8, 68, 'V1.2', 1, 4, 732, 4290, 784),
(9, 69, 'V1.2', 1, 4, 745, 4380, 797),
(10, 70, 'V1.2', 1, 4, 758, 4470, 810),
(11, 71, 'V1.2', 1, 4, 771, 4560, 823),
(12, 72, 'V1.2', 1, 4, 784, 4650, 836);

-- @table {"simulated": true, "domain": "B", "category": "城建与生产队列", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ct_lane` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `lane_e` INT NOT NULL COMMENT '队列类型',
  `cap_n` INT NOT NULL COMMENT '排队容量',
  `unlock_n` INT NOT NULL COMMENT '开放星港等级',
  `pause_b` TINYINT NOT NULL COMMENT '可暂停开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：生产与建造队列容量';
INSERT INTO `sx_ct_lane` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `lane_e`, `cap_n`, `unlock_n`, `pause_b`) VALUES
(1, 61, 'V1.2', 1, 3, 95, 1, 1),
(2, 62, 'V1.2', 1, 7, 108, 2, 1),
(3, 63, 'V1.2', 1, 11, 121, 3, 1),
(4, 64, 'V1.2', 1, 3, 134, 4, 0),
(5, 65, 'V1.2', 1, 7, 147, 1, 1),
(6, 66, 'V1.2', 1, 11, 160, 2, 1),
(7, 67, 'V1.2', 1, 3, 173, 3, 1),
(8, 68, 'V1.2', 1, 7, 186, 4, 0),
(9, 69, 'V1.2', 1, 11, 199, 1, 1),
(10, 70, 'V1.2', 1, 3, 212, 2, 1),
(11, 71, 'V1.2', 1, 7, 225, 3, 1),
(12, 72, 'V1.2', 1, 11, 238, 4, 0);

-- @table {"simulated": true, "domain": "B", "category": "城建与生产队列", "seed_kind": "main", "logical_relations": [{"column": "site_k", "target_table": "sx_ct_site", "target_column": "cfg_k", "optional_zero": false}, {"column": "item_k", "target_table": "sx_it_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ct_output` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `site_k` BIGINT NOT NULL COMMENT '设施键',
  `item_k` BIGINT NOT NULL COMMENT '产出道具键',
  `yield_n` INT NOT NULL COMMENT '周期产量',
  `tick_s` INT NOT NULL COMMENT '产出周期秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：设施资源产出周期';
INSERT INTO `sx_ct_output` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `site_k`, `item_k`, `yield_n`, `tick_s`) VALUES
(1, 61, 'V1.2', 1, 1, 1, 186, 1320),
(2, 62, 'V1.2', 1, 2, 6, 199, 1410),
(3, 63, 'V1.2', 1, 3, 11, 212, 1500),
(4, 64, 'V1.2', 1, 4, 16, 225, 1590),
(5, 65, 'V1.2', 1, 5, 21, 238, 1680),
(6, 66, 'V1.2', 1, 6, 26, 251, 1770),
(7, 67, 'V1.2', 1, 7, 31, 264, 1860),
(8, 68, 'V1.2', 1, 8, 36, 277, 1950),
(9, 69, 'V1.2', 1, 9, 41, 290, 2040),
(10, 70, 'V1.2', 1, 10, 46, 303, 2130),
(11, 71, 'V1.2', 1, 11, 3, 316, 2220),
(12, 72, 'V1.2', 1, 12, 8, 329, 2310);

-- @table {"simulated": true, "domain": "B", "category": "城建与生产队列", "seed_kind": "main", "logical_relations": [{"column": "site_k", "target_table": "sx_ct_site", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "prior_k", "target_table": "sx_ct_site", "target_column": "cfg_k", "optional_zero": true}]}
CREATE TABLE `sx_ct_prereq` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `site_k` BIGINT NOT NULL COMMENT '目标设施键',
  `prior_k` BIGINT NOT NULL COMMENT '依赖设施键',
  `need_lv` INT NOT NULL COMMENT '前置等级',
  `rule_e` INT NOT NULL COMMENT '前置组合逻辑',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：设施升级的逻辑前置';
INSERT INTO `sx_ct_prereq` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `site_k`, `prior_k`, `need_lv`, `rule_e`) VALUES
(1, 61, 'V1.2', 1, 1, 0, 1, 19),
(2, 62, 'V1.2', 1, 2, 1, 2, 43),
(3, 63, 'V1.2', 1, 3, 2, 3, 67),
(4, 64, 'V1.2', 1, 4, 3, 4, 19),
(5, 65, 'V1.2', 1, 5, 4, 1, 43),
(6, 66, 'V1.2', 1, 6, 5, 2, 67),
(7, 67, 'V1.2', 1, 7, 6, 3, 19),
(8, 68, 'V1.2', 1, 8, 7, 4, 43),
(9, 69, 'V1.2', 1, 9, 8, 1, 67),
(10, 70, 'V1.2', 1, 10, 9, 2, 19),
(11, 71, 'V1.2', 1, 11, 10, 3, 43),
(12, 72, 'V1.2', 1, 12, 11, 4, 67);

-- @table {"simulated": true, "domain": "B", "category": "城建与生产队列", "seed_kind": "main", "logical_relations": [{"column": "site_k", "target_table": "sx_ct_site", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ct_repair` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `site_k` BIGINT NOT NULL COMMENT '设施键',
  `fee_n` INT NOT NULL COMMENT '修复资源',
  `cd_s` INT NOT NULL COMMENT '修复冷却秒',
  `ratio_pm` INT NOT NULL COMMENT '恢复耐久千分比',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：受损设施修复资源与等待';
INSERT INTO `sx_ct_repair` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `site_k`, `fee_n`, `cd_s`, `ratio_pm`) VALUES
(1, 61, 'V1.2', 1, 1, 121, 1140, 670),
(2, 62, 'V1.2', 1, 2, 134, 1230, 689),
(3, 63, 'V1.2', 1, 3, 147, 1320, 708),
(4, 64, 'V1.2', 1, 4, 160, 1410, 727),
(5, 65, 'V1.2', 1, 5, 173, 1500, 746),
(6, 66, 'V1.2', 1, 6, 186, 1590, 765),
(7, 67, 'V1.2', 1, 7, 199, 1680, 784),
(8, 68, 'V1.2', 1, 8, 212, 1770, 803),
(9, 69, 'V1.2', 1, 9, 225, 1860, 822),
(10, 70, 'V1.2', 1, 10, 238, 1950, 841),
(11, 71, 'V1.2', 1, 11, 251, 2040, 860),
(12, 72, 'V1.2', 1, 12, 264, 2130, 879);
