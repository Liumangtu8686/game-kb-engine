-- simulated: true；运行记录与统计
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "K", "category": "运行记录与统计", "seed_kind": "main", "logical_relations": [{"column": "player_k", "target_table": "sx_ac_profile", "target_column": "cfg_k", "optional_zero": false}, {"column": "offer_k", "target_table": "sx_cm_offer", "target_column": "cfg_k", "optional_zero": false}, {"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_op_trace` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `player_k` BIGINT NOT NULL COMMENT '虚构指挥官键',
  `offer_k` BIGINT NOT NULL COMMENT '购买礼包键',
  `bundle_k` BIGINT NOT NULL COMMENT '发奖包键',
  `state_e` INT NOT NULL COMMENT '处理状态',
  `stamp_ts` BIGINT NOT NULL COMMENT '事件Unix秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：虚构礼包发奖操作轨迹样例';
INSERT INTO `sx_op_trace` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `player_k`, `offer_k`, `bundle_k`, `state_e`, `stamp_ts`) VALUES
(1, 61, 'V1.2', 1, 1, 1, 1, 11, 1930435200),
(2, 62, 'V1.2', 1, 2, 2, 2, 23, 1930521600),
(3, 63, 'V1.2', 1, 3, 3, 3, 37, 1930608000),
(4, 64, 'V1.2', 1, 4, 4, 4, 11, 1930694400),
(5, 65, 'V1.2', 1, 5, 5, 5, 23, 1930780800),
(6, 66, 'V1.2', 1, 6, 6, 6, 37, 1930867200),
(7, 67, 'V1.2', 1, 7, 7, 7, 11, 1930953600),
(8, 68, 'V1.2', 1, 8, 8, 8, 23, 1931040000),
(9, 69, 'V1.2', 1, 9, 9, 9, 37, 1931126400),
(10, 70, 'V1.2', 1, 10, 10, 10, 11, 1931212800),
(11, 71, 'V1.2', 1, 11, 11, 11, 23, 1931299200),
(12, 72, 'V1.2', 1, 12, 12, 12, 37, 1931385600);

-- @table {"simulated": true, "domain": "K", "category": "运行记录与统计", "seed_kind": "main", "logical_relations": [{"column": "sector_k", "target_table": "sx_mp_sector", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_op_rollup` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `sector_k` BIGINT NOT NULL COMMENT '星区键',
  `span_s` INT NOT NULL COMMENT '汇总周期秒',
  `gather_n` INT NOT NULL COMMENT '采集总量',
  `visit_n` INT NOT NULL COMMENT '参与舰队数',
  `stamp_ts` BIGINT NOT NULL COMMENT '统计Unix秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：虚构星区周期采集汇总样例';
INSERT INTO `sx_op_rollup` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `sector_k`, `span_s`, `gather_n`, `visit_n`, `stamp_ts`) VALUES
(1, 61, 'V1.2', 1, 1, 960, 238, 134, 1930435200),
(2, 62, 'V1.2', 1, 2, 1050, 251, 147, 1930521600),
(3, 63, 'V1.2', 1, 3, 1140, 264, 160, 1930608000),
(4, 64, 'V1.2', 1, 4, 1230, 277, 173, 1930694400),
(5, 65, 'V1.2', 1, 5, 1320, 290, 186, 1930780800),
(6, 66, 'V1.2', 1, 6, 1410, 303, 199, 1930867200),
(7, 67, 'V1.2', 1, 7, 1500, 316, 212, 1930953600),
(8, 68, 'V1.2', 1, 8, 1590, 329, 225, 1931040000),
(9, 69, 'V1.2', 1, 9, 1680, 342, 238, 1931126400),
(10, 70, 'V1.2', 1, 10, 1770, 355, 251, 1931212800),
(11, 71, 'V1.2', 1, 11, 1860, 368, 264, 1931299200),
(12, 72, 'V1.2', 1, 12, 1950, 381, 277, 1931385600);
