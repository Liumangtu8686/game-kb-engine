-- simulated: true；科技与研究
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "B", "category": "科技与研究", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "prior_k", "target_table": "sx_rs_person", "target_column": "cfg_k", "optional_zero": true}]}
CREATE TABLE `sx_rs_person` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `prior_k` BIGINT NOT NULL COMMENT '前置研究键',
  `need_lv` INT NOT NULL COMMENT '前置等级',
  `span_s` INT NOT NULL COMMENT '基础研究秒',
  `need_s` VARCHAR(240) NOT NULL COMMENT '额外条件串',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：个人研究分支与解锁';
INSERT INTO `sx_rs_person` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `prior_k`, `need_lv`, `span_s`, `need_s`) VALUES
(1, 61, 'V1.2', 1, 0, 1, 870, 'port>=1&step>=1'),
(2, 62, 'V1.2', 1, 1, 2, 960, 'port>=2&step>=2'),
(3, 63, 'V1.2', 1, 2, 3, 1050, 'port>=3&step>=3'),
(4, 64, 'V1.2', 1, 3, 4, 1140, 'port>=4&step>=4'),
(5, 65, 'V1.2', 1, 4, 1, 1230, 'port>=1&step>=1'),
(6, 66, 'V1.2', 1, 5, 2, 1320, 'port>=2&step>=2'),
(7, 67, 'V1.2', 1, 6, 3, 1410, 'port>=3&step>=3'),
(8, 68, 'V1.2', 1, 7, 4, 1500, 'port>=4&step>=4'),
(9, 69, 'V1.2', 1, 8, 1, 1590, 'port>=1&step>=1'),
(10, 70, 'V1.2', 1, 9, 2, 1680, 'port>=2&step>=2'),
(11, 71, 'V1.2', 1, 10, 3, 1770, 'port>=3&step>=3'),
(12, 72, 'V1.2', 1, 11, 4, 1860, 'port>=4&step>=4');

-- @table {"simulated": true, "domain": "B", "category": "科技与研究", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_rs_union` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `fee_pm` INT NOT NULL COMMENT '科研消耗千分比系数',
  `don_n` INT NOT NULL COMMENT '单次捐献资源',
  `cap_n` INT NOT NULL COMMENT '每日捐献上限',
  `cd_s` INT NOT NULL COMMENT '捐献冷却秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：星盟研究捐献消耗系数';
INSERT INTO `sx_rs_union` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `fee_pm`, `don_n`, `cap_n`, `cd_s`) VALUES
(1, 61, 'V1.2', 1, 1270, 238, 69, 420),
(2, 62, 'V1.2', 1, 841, 251, 82, 510),
(3, 63, 'V1.2', 1, 860, 264, 95, 600),
(4, 64, 'V1.2', 1, 879, 277, 108, 690),
(5, 65, 'V1.2', 1, 898, 290, 121, 780),
(6, 66, 'V1.2', 1, 917, 303, 134, 870),
(7, 67, 'V1.2', 1, 936, 316, 147, 960),
(8, 68, 'V1.2', 1, 955, 329, 160, 1050),
(9, 69, 'V1.2', 1, 974, 342, 173, 1140),
(10, 70, 'V1.2', 1, 993, 355, 186, 1230),
(11, 71, 'V1.2', 1, 1012, 368, 199, 1320),
(12, 72, 'V1.2', 1, 1031, 381, 212, 1410);

-- @table {"simulated": true, "domain": "B", "category": "科技与研究", "seed_kind": "detail", "logical_relations": [{"column": "effect_k", "target_table": "sx_sk_effect", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "cfg_k", "target_table": "sx_rs_person", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_rs_level` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `step_n` INT NOT NULL COMMENT '研究等级',
  `need_n` INT NOT NULL COMMENT '升级研究点',
  `gain_bp` INT NOT NULL COMMENT '效果万分比',
  `effect_k` BIGINT NOT NULL COMMENT '成长效果键',
  PRIMARY KEY (`cfg_k`, `step_n`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：个人与星盟科研等级效果';
INSERT INTO `sx_rs_level` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `step_n`, `need_n`, `gain_bp`, `effect_k`) VALUES
(1, 61, 'V1.2', 1, 1, 95, 1033, 1),
(2, 62, 'V1.2', 1, 1, 108, 1170, 2),
(3, 63, 'V1.2', 1, 1, 121, 1307, 3),
(4, 64, 'V1.2', 1, 1, 134, 1444, 4),
(5, 65, 'V1.2', 1, 1, 147, 1581, 5),
(6, 66, 'V1.2', 1, 1, 160, 1718, 6),
(7, 67, 'V1.2', 1, 1, 173, 1855, 7),
(8, 68, 'V1.2', 1, 1, 186, 1992, 8),
(9, 69, 'V1.2', 1, 1, 199, 2129, 9),
(10, 70, 'V1.2', 1, 1, 212, 2266, 10),
(11, 71, 'V1.2', 1, 1, 225, 2403, 11),
(12, 72, 'V1.2', 1, 1, 238, 2540, 12),
(1, 61, 'V1.2', 1, 2, 264, 2677, 1),
(2, 62, 'V1.2', 1, 2, 277, 2814, 2),
(3, 63, 'V1.2', 1, 2, 290, 2951, 3),
(4, 64, 'V1.2', 1, 2, 303, 3088, 4),
(5, 65, 'V1.2', 1, 2, 316, 3225, 5),
(6, 66, 'V1.2', 1, 2, 329, 3362, 6),
(7, 67, 'V1.2', 1, 2, 342, 3499, 7),
(8, 68, 'V1.2', 1, 2, 355, 3636, 8),
(9, 69, 'V1.2', 1, 2, 368, 3773, 9),
(10, 70, 'V1.2', 1, 2, 381, 3910, 10),
(11, 71, 'V1.2', 1, 2, 394, 4047, 11),
(12, 72, 'V1.2', 1, 2, 407, 4184, 12),
(1, 61, 'V1.2', 1, 3, 433, 4321, 1),
(2, 62, 'V1.2', 1, 3, 446, 4458, 2),
(3, 63, 'V1.2', 1, 3, 459, 4595, 3),
(4, 64, 'V1.2', 1, 3, 472, 4732, 4),
(5, 65, 'V1.2', 1, 3, 485, 4869, 5),
(6, 66, 'V1.2', 1, 3, 498, 306, 6),
(7, 67, 'V1.2', 1, 3, 511, 443, 7),
(8, 68, 'V1.2', 1, 3, 524, 580, 8),
(9, 69, 'V1.2', 1, 3, 537, 717, 9),
(10, 70, 'V1.2', 1, 3, 550, 854, 10),
(11, 71, 'V1.2', 1, 3, 563, 991, 11),
(12, 72, 'V1.2', 1, 3, 576, 1128, 12),
(1, 61, 'V1.2', 1, 4, 602, 1265, 1),
(2, 62, 'V1.2', 1, 4, 615, 1402, 2),
(3, 63, 'V1.2', 1, 4, 628, 1539, 3),
(4, 64, 'V1.2', 1, 4, 641, 1676, 4),
(5, 65, 'V1.2', 1, 4, 654, 1813, 5),
(6, 66, 'V1.2', 1, 4, 667, 1950, 6),
(7, 67, 'V1.2', 1, 4, 680, 2087, 7),
(8, 68, 'V1.2', 1, 4, 693, 2224, 8),
(9, 69, 'V1.2', 1, 4, 706, 2361, 9),
(10, 70, 'V1.2', 1, 4, 719, 2498, 10),
(11, 71, 'V1.2', 1, 4, 732, 2635, 11),
(12, 72, 'V1.2', 1, 4, 745, 2772, 12);
