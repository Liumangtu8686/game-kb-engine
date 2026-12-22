-- simulated: true；竞技与排行榜
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "G", "category": "竞技与排行榜", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ar_queue` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `gap_n` INT NOT NULL COMMENT '初始分差范围',
  `wait_ms` INT NOT NULL COMMENT '扩圈等待毫秒',
  `step_n` INT NOT NULL COMMENT '扩圈分差',
  `cap_n` INT NOT NULL COMMENT '每日匹配上限',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：竞技匹配分差与等待';
INSERT INTO `sx_ar_queue` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `gap_n`, `wait_ms`, `step_n`, `cap_n`) VALUES
(1, 61, 'V1.2', 1, 56, 700, 3, 225),
(2, 62, 'V1.2', 1, 69, 810, 6, 238),
(3, 63, 'V1.2', 1, 82, 920, 9, 251),
(4, 64, 'V1.2', 1, 95, 1030, 12, 264),
(5, 65, 'V1.2', 1, 108, 1140, 15, 277),
(6, 66, 'V1.2', 1, 121, 1250, 18, 290),
(7, 67, 'V1.2', 1, 134, 1360, 21, 303),
(8, 68, 'V1.2', 1, 147, 1470, 24, 316),
(9, 69, 'V1.2', 1, 160, 1580, 27, 329),
(10, 70, 'V1.2', 1, 173, 1690, 30, 342),
(11, 71, 'V1.2', 1, 186, 1800, 33, 355),
(12, 72, 'V1.2', 1, 199, 1910, 36, 368);

-- @table {"simulated": true, "domain": "G", "category": "竞技与排行榜", "seed_kind": "main", "logical_relations": [{"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ar_band` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `rank_lo` INT NOT NULL COMMENT '区间起始名次',
  `rank_hi` INT NOT NULL COMMENT '区间结束名次',
  `bundle_k` BIGINT NOT NULL COMMENT '名次奖励包',
  `tick_s` INT NOT NULL COMMENT '结算周期秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：竞技排名区间发奖';
INSERT INTO `sx_ar_band` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `rank_lo`, `rank_hi`, `bundle_k`, `tick_s`) VALUES
(1, 61, 'V1.2', 1, 1, 11, 1, 1410),
(2, 62, 'V1.2', 1, 12, 22, 2, 1500),
(3, 63, 'V1.2', 1, 23, 33, 3, 1590),
(4, 64, 'V1.2', 1, 34, 44, 4, 1680),
(5, 65, 'V1.2', 1, 45, 55, 5, 1770),
(6, 66, 'V1.2', 1, 56, 66, 6, 1860),
(7, 67, 'V1.2', 1, 67, 77, 7, 1950),
(8, 68, 'V1.2', 1, 78, 88, 8, 2040),
(9, 69, 'V1.2', 1, 89, 99, 9, 2130),
(10, 70, 'V1.2', 1, 100, 110, 10, 2220),
(11, 71, 'V1.2', 1, 111, 121, 11, 2310),
(12, 72, 'V1.2', 1, 122, 132, 12, 2400);

-- @table {"simulated": true, "domain": "G", "category": "竞技与排行榜", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ar_score` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `tier_e` INT NOT NULL COMMENT '竞技分段',
  `win_n` INT NOT NULL COMMENT '胜利积分',
  `lose_n` INT NOT NULL COMMENT '失败扣分',
  `streak_n` INT NOT NULL COMMENT '连胜加分',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：竞技胜负积分变化';
INSERT INTO `sx_ar_score` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `tier_e`, `win_n`, `lose_n`, `streak_n`) VALUES
(1, 61, 'V1.2', 1, 2, 225, 212, 134),
(2, 62, 'V1.2', 1, 5, 238, 225, 147),
(3, 63, 'V1.2', 1, 8, 251, 238, 160),
(4, 64, 'V1.2', 1, 2, 264, 251, 173),
(5, 65, 'V1.2', 1, 5, 277, 264, 186),
(6, 66, 'V1.2', 1, 8, 290, 277, 199),
(7, 67, 'V1.2', 1, 2, 303, 290, 212),
(8, 68, 'V1.2', 1, 5, 316, 303, 225),
(9, 69, 'V1.2', 1, 8, 329, 316, 238),
(10, 70, 'V1.2', 1, 2, 342, 329, 251),
(11, 71, 'V1.2', 1, 5, 355, 342, 264),
(12, 72, 'V1.2', 1, 8, 368, 355, 277);
