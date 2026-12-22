-- simulated: true；军队与招募训练
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "D", "category": "军队与招募训练", "seed_kind": "main", "logical_relations": [{"column": "item_k", "target_table": "sx_it_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_tr_unit` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `tier_e` INT NOT NULL COMMENT '兵种阶级',
  `atk_n` INT NOT NULL COMMENT '舰船攻击',
  `hp_n` INT NOT NULL COMMENT '舰船耐久',
  `train_s` INT NOT NULL COMMENT '单舰训练秒',
  `item_k` BIGINT NOT NULL COMMENT '训练资源道具',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：舰队兵种训练与基础战力';
INSERT INTO `sx_tr_unit` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `tier_e`, `atk_n`, `hp_n`, `train_s`, `item_k`) VALUES
(1, 61, 'V1.2', 1, 2, 199, 173, 510, 1),
(2, 62, 'V1.2', 1, 5, 212, 186, 600, 6),
(3, 63, 'V1.2', 1, 8, 225, 199, 690, 11),
(4, 64, 'V1.2', 1, 2, 238, 212, 780, 16),
(5, 65, 'V1.2', 1, 5, 251, 225, 870, 21),
(6, 66, 'V1.2', 1, 8, 264, 238, 960, 26),
(7, 67, 'V1.2', 1, 2, 277, 251, 1050, 31),
(8, 68, 'V1.2', 1, 5, 290, 264, 1140, 36),
(9, 69, 'V1.2', 1, 8, 303, 277, 1230, 41),
(10, 70, 'V1.2', 1, 2, 316, 290, 1320, 46),
(11, 71, 'V1.2', 1, 5, 329, 303, 1410, 3),
(12, 72, 'V1.2', 1, 8, 342, 316, 1500, 8);

-- @table {"simulated": true, "domain": "D", "category": "军队与招募训练", "seed_kind": "main", "logical_relations": [{"column": "pool_k", "target_table": "sx_rw_pool", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "cost_s", "target_table": "sx_it_core", "target_column": "cfg_k", "encoding": "reward_v1"}]}
CREATE TABLE `sx_tr_recruit` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `pool_k` BIGINT NOT NULL COMMENT '招募奖池键',
  `lim_n` INT NOT NULL COMMENT '批次招募上限',
  `cost_s` VARCHAR(240) NOT NULL COMMENT '招募消耗串',
  `cd_s` INT NOT NULL COMMENT '免费招募冷却秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：招募入口与舰长奖池';
INSERT INTO `sx_tr_recruit` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `pool_k`, `lim_n`, `cost_s`, `cd_s`) VALUES
(1, 61, 'V1.2', 1, 1, 160, 'item:1*3|item:12*5', 1320),
(2, 62, 'V1.2', 1, 2, 173, 'item:2*4|item:13*6', 1410),
(3, 63, 'V1.2', 1, 3, 186, 'item:3*5|item:14*7', 1500),
(4, 64, 'V1.2', 1, 4, 199, 'item:4*6|item:15*8', 1590),
(5, 65, 'V1.2', 1, 5, 212, 'item:5*7|item:16*9', 1680),
(6, 66, 'V1.2', 1, 6, 225, 'item:6*8|item:17*10', 1770),
(7, 67, 'V1.2', 1, 7, 238, 'item:7*9|item:18*11', 1860),
(8, 68, 'V1.2', 1, 8, 251, 'item:8*10|item:19*12', 1950),
(9, 69, 'V1.2', 1, 9, 264, 'item:9*11|item:20*13', 2040),
(10, 70, 'V1.2', 1, 10, 277, 'item:10*12|item:21*14', 2130),
(11, 71, 'V1.2', 1, 11, 290, 'item:11*13|item:22*15', 2220),
(12, 72, 'V1.2', 1, 12, 303, 'item:12*14|item:23*16', 2310);

-- @table {"simulated": true, "domain": "D", "category": "军队与招募训练", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_tr_boost` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `cd_s` INT NOT NULL COMMENT '训练领取冷却秒',
  `cut_s` INT NOT NULL COMMENT '加速时长秒',
  `lane_e` INT NOT NULL COMMENT '适用训练队列',
  `fee_n` INT NOT NULL COMMENT '加速消耗',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：训练批量加速与领取冷却';
INSERT INTO `sx_tr_boost` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `cd_s`, `cut_s`, `lane_e`, `fee_n`) VALUES
(1, 61, 'V1.2', 1, 570, 1590, 3, 225),
(2, 62, 'V1.2', 1, 420, 1680, 7, 238),
(3, 63, 'V1.2', 1, 510, 1770, 11, 251),
(4, 64, 'V1.2', 1, 600, 1860, 3, 264),
(5, 65, 'V1.2', 1, 690, 1950, 7, 277),
(6, 66, 'V1.2', 1, 780, 2040, 11, 290),
(7, 67, 'V1.2', 1, 870, 2130, 3, 303),
(8, 68, 'V1.2', 1, 960, 2220, 7, 316),
(9, 69, 'V1.2', 1, 1050, 2310, 11, 329),
(10, 70, 'V1.2', 1, 1140, 2400, 3, 342),
(11, 71, 'V1.2', 1, 1230, 2490, 7, 355),
(12, 72, 'V1.2', 1, 1320, 2580, 11, 368);
