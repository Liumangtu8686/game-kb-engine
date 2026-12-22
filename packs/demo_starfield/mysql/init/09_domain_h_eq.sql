-- simulated: true；装备与制造
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "H", "category": "装备与制造", "seed_kind": "main", "logical_relations": [{"column": "hero_k", "target_table": "sx_hr_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_eq_core` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `slot_e` INT NOT NULL COMMENT '舰装部位',
  `tier_e` INT NOT NULL COMMENT '舰装品质',
  `atk_n` INT NOT NULL COMMENT '攻击属性',
  `def_n` INT NOT NULL COMMENT '防御属性',
  `hero_k` BIGINT NOT NULL COMMENT '适配舰长键',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：舰装部位与基础属性';
INSERT INTO `sx_eq_core` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `slot_e`, `tier_e`, `atk_n`, `def_n`, `hero_k`) VALUES
(1, 73, 'V1.2', 1, 2, 2, 134, 134, 1),
(2, 74, 'V1.2', 1, 5, 5, 147, 147, 2),
(3, 75, 'V1.2', 1, 8, 8, 160, 160, 3),
(4, 76, 'V1.2', 1, 2, 2, 173, 173, 4),
(5, 77, 'V1.2', 1, 5, 5, 186, 186, 5),
(6, 78, 'V1.2', 1, 8, 8, 199, 199, 6),
(7, 79, 'V1.2', 1, 2, 2, 212, 212, 7),
(8, 80, 'V1.2', 1, 5, 5, 225, 225, 8),
(9, 81, 'V1.2', 1, 8, 8, 238, 238, 9),
(10, 82, 'V1.2', 1, 2, 2, 251, 251, 10),
(11, 83, 'V1.2', 1, 5, 5, 264, 264, 11),
(12, 84, 'V1.2', 1, 8, 8, 277, 277, 12);

-- @table {"simulated": true, "domain": "H", "category": "装备与制造", "seed_kind": "main", "logical_relations": [{"column": "equip_k", "target_table": "sx_eq_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "parts_s", "target_table": "sx_it_core", "target_column": "cfg_k", "encoding": "reward_v1"}]}
CREATE TABLE `sx_eq_forge` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `equip_k` BIGINT NOT NULL COMMENT '产出舰装键',
  `parts_s` VARCHAR(240) NOT NULL COMMENT '制造投入串',
  `span_s` INT NOT NULL COMMENT '制造时长秒',
  `odds_bp` INT NOT NULL COMMENT '额外产出万分比',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：舰装制造配方与耗时';
INSERT INTO `sx_eq_forge` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `equip_k`, `parts_s`, `span_s`, `odds_bp`) VALUES
(1, 73, 'V1.2', 1, 1, 'item:1*3|item:12*5', 1410, 2129),
(2, 74, 'V1.2', 1, 2, 'item:2*4|item:13*6', 1500, 2266),
(3, 75, 'V1.2', 1, 3, 'item:3*5|item:14*7', 1590, 2403),
(4, 76, 'V1.2', 1, 4, 'item:4*6|item:15*8', 1680, 2540),
(5, 77, 'V1.2', 1, 5, 'item:5*7|item:16*9', 1770, 2677),
(6, 78, 'V1.2', 1, 6, 'item:6*8|item:17*10', 1860, 2814),
(7, 79, 'V1.2', 1, 7, 'item:7*9|item:18*11', 1950, 2951),
(8, 80, 'V1.2', 1, 8, 'item:8*10|item:19*12', 2040, 3088),
(9, 81, 'V1.2', 1, 9, 'item:9*11|item:20*13', 2130, 3225),
(10, 82, 'V1.2', 1, 10, 'item:10*12|item:21*14', 2220, 3362),
(11, 83, 'V1.2', 1, 11, 'item:11*13|item:22*15', 2310, 3499),
(12, 84, 'V1.2', 1, 12, 'item:12*14|item:23*16', 2400, 3636);

-- @table {"simulated": true, "domain": "H", "category": "装备与制造", "seed_kind": "detail", "logical_relations": [{"column": "item_k", "target_table": "sx_it_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "cfg_k", "target_table": "sx_eq_core", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_eq_level` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `step_n` INT NOT NULL COMMENT '强化等级',
  `item_k` BIGINT NOT NULL COMMENT '强化道具键',
  `need_n` INT NOT NULL COMMENT '强化材料数',
  `gain_bp` INT NOT NULL COMMENT '强化效果万分比',
  PRIMARY KEY (`cfg_k`, `step_n`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：舰装强化等级与材料';
INSERT INTO `sx_eq_level` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `step_n`, `item_k`, `need_n`, `gain_bp`) VALUES
(1, 73, 'V1.2', 1, 1, 1, 121, 1307),
(2, 74, 'V1.2', 1, 1, 6, 134, 1444),
(3, 75, 'V1.2', 1, 1, 11, 147, 1581),
(4, 76, 'V1.2', 1, 1, 16, 160, 1718),
(5, 77, 'V1.2', 1, 1, 21, 173, 1855),
(6, 78, 'V1.2', 1, 1, 26, 186, 1992),
(7, 79, 'V1.2', 1, 1, 31, 199, 2129),
(8, 80, 'V1.2', 1, 1, 36, 212, 2266),
(9, 81, 'V1.2', 1, 1, 41, 225, 2403),
(10, 82, 'V1.2', 1, 1, 46, 238, 2540),
(11, 83, 'V1.2', 1, 1, 3, 251, 2677),
(12, 84, 'V1.2', 1, 1, 8, 264, 2814),
(1, 73, 'V1.2', 1, 2, 14, 290, 2951),
(2, 74, 'V1.2', 1, 2, 19, 303, 3088),
(3, 75, 'V1.2', 1, 2, 24, 316, 3225),
(4, 76, 'V1.2', 1, 2, 29, 329, 3362),
(5, 77, 'V1.2', 1, 2, 34, 342, 3499),
(6, 78, 'V1.2', 1, 2, 39, 355, 3636),
(7, 79, 'V1.2', 1, 2, 44, 368, 3773),
(8, 80, 'V1.2', 1, 2, 1, 381, 3910),
(9, 81, 'V1.2', 1, 2, 6, 394, 4047),
(10, 82, 'V1.2', 1, 2, 11, 407, 4184),
(11, 83, 'V1.2', 1, 2, 16, 420, 4321),
(12, 84, 'V1.2', 1, 2, 21, 433, 4458),
(1, 73, 'V1.2', 1, 3, 27, 459, 4595),
(2, 74, 'V1.2', 1, 3, 32, 472, 4732),
(3, 75, 'V1.2', 1, 3, 37, 485, 4869),
(4, 76, 'V1.2', 1, 3, 42, 498, 306),
(5, 77, 'V1.2', 1, 3, 47, 511, 443),
(6, 78, 'V1.2', 1, 3, 4, 524, 580),
(7, 79, 'V1.2', 1, 3, 9, 537, 717),
(8, 80, 'V1.2', 1, 3, 14, 550, 854),
(9, 81, 'V1.2', 1, 3, 19, 563, 991),
(10, 82, 'V1.2', 1, 3, 24, 576, 1128),
(11, 83, 'V1.2', 1, 3, 29, 589, 1265),
(12, 84, 'V1.2', 1, 3, 34, 602, 1402),
(1, 73, 'V1.2', 1, 4, 40, 628, 1539),
(2, 74, 'V1.2', 1, 4, 45, 641, 1676),
(3, 75, 'V1.2', 1, 4, 2, 654, 1813),
(4, 76, 'V1.2', 1, 4, 7, 667, 1950),
(5, 77, 'V1.2', 1, 4, 12, 680, 2087),
(6, 78, 'V1.2', 1, 4, 17, 693, 2224),
(7, 79, 'V1.2', 1, 4, 22, 706, 2361),
(8, 80, 'V1.2', 1, 4, 27, 719, 2498),
(9, 81, 'V1.2', 1, 4, 32, 732, 2635),
(10, 82, 'V1.2', 1, 4, 37, 745, 2772),
(11, 83, 'V1.2', 1, 4, 42, 758, 2909),
(12, 84, 'V1.2', 1, 4, 47, 771, 3046);
