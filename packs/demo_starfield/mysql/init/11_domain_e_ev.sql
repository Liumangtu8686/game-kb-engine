-- simulated: true；活动与赛季
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "E", "category": "活动与赛季", "seed_kind": "main", "logical_relations": [{"column": "route_k", "target_table": "sx_ex_route", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ev_season` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `begin_ts` BIGINT NOT NULL COMMENT '开始Unix秒',
  `close_ts` BIGINT NOT NULL COMMENT '结束Unix秒',
  `route_k` BIGINT NOT NULL COMMENT '跨服路由键',
  `on_b` TINYINT NOT NULL COMMENT '赛季开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：跨服远征赛季绝对时间窗口';
INSERT INTO `sx_ev_season` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `begin_ts`, `close_ts`, `route_k`, `on_b`) VALUES
(1, 61, 'V1.2', 1, 1930435200, 1932289200, 1, 1),
(2, 62, 'V1.2', 1, 1930521600, 1932375600, 2, 1),
(3, 63, 'V1.2', 1, 1930608000, 1932462000, 3, 1),
(4, 64, 'V1.2', 1, 1930694400, 1932548400, 4, 0),
(5, 65, 'V1.2', 1, 1930780800, 1932634800, 5, 1),
(6, 66, 'V1.2', 1, 1930867200, 1932721200, 6, 1),
(7, 67, 'V1.2', 1, 1930953600, 1932807600, 7, 1),
(8, 68, 'V1.2', 1, 1931040000, 1932894000, 8, 0),
(9, 69, 'V1.2', 1, 1931126400, 1932980400, 9, 1),
(10, 70, 'V1.2', 1, 1931212800, 1933066800, 10, 1),
(11, 71, 'V1.2', 1, 1931299200, 1933153200, 11, 1),
(12, 72, 'V1.2', 1, 1931385600, 1933239600, 12, 0);

-- @table {"simulated": true, "domain": "E", "category": "活动与赛季", "seed_kind": "main", "logical_relations": [{"column": "season_k", "target_table": "sx_ev_season", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ev_stage` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `season_k` BIGINT NOT NULL COMMENT '赛季键',
  `open_day` INT NOT NULL COMMENT '开服后开放日',
  `span_s` INT NOT NULL COMMENT '阶段持续秒',
  `goal_n` INT NOT NULL COMMENT '阶段目标',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：赛季阶段目标与相对窗口';
INSERT INTO `sx_ev_stage` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `season_k`, `open_day`, `span_s`, `goal_n`) VALUES
(1, 61, 'V1.2', 1, 1, 1, 420, 225),
(2, 62, 'V1.2', 1, 2, 2, 510, 238),
(3, 63, 'V1.2', 1, 3, 3, 600, 251),
(4, 64, 'V1.2', 1, 4, 4, 690, 264),
(5, 65, 'V1.2', 1, 5, 5, 780, 277),
(6, 66, 'V1.2', 1, 6, 6, 870, 290),
(7, 67, 'V1.2', 1, 7, 7, 960, 303),
(8, 68, 'V1.2', 1, 8, 8, 1050, 316),
(9, 69, 'V1.2', 1, 9, 9, 1140, 329),
(10, 70, 'V1.2', 1, 10, 10, 1230, 342),
(11, 71, 'V1.2', 1, 11, 11, 1320, 355),
(12, 72, 'V1.2', 1, 12, 12, 1410, 368);

-- @table {"simulated": true, "domain": "E", "category": "活动与赛季", "seed_kind": "main", "logical_relations": [{"column": "season_k", "target_table": "sx_ev_season", "target_column": "cfg_k", "optional_zero": false}, {"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ev_milestone` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `season_k` BIGINT NOT NULL COMMENT '赛季键',
  `need_n` INT NOT NULL COMMENT '积分门槛',
  `bundle_k` BIGINT NOT NULL COMMENT '里程碑奖励包',
  `on_b` TINYINT NOT NULL COMMENT '里程碑开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：赛季里程碑积分奖励';
INSERT INTO `sx_ev_milestone` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `season_k`, `need_n`, `bundle_k`, `on_b`) VALUES
(1, 61, 'V1.2', 1, 1, 160, 1, 1),
(2, 62, 'V1.2', 1, 2, 173, 2, 1),
(3, 63, 'V1.2', 1, 3, 186, 3, 1),
(4, 64, 'V1.2', 1, 4, 199, 4, 0),
(5, 65, 'V1.2', 1, 5, 212, 5, 1),
(6, 66, 'V1.2', 1, 6, 225, 6, 1),
(7, 67, 'V1.2', 1, 7, 238, 7, 1),
(8, 68, 'V1.2', 1, 8, 251, 8, 0),
(9, 69, 'V1.2', 1, 9, 264, 9, 1),
(10, 70, 'V1.2', 1, 10, 277, 10, 1),
(11, 71, 'V1.2', 1, 11, 290, 11, 1),
(12, 72, 'V1.2', 1, 12, 303, 12, 0);

-- @table {"simulated": true, "domain": "E", "category": "活动与赛季", "seed_kind": "main", "logical_relations": [{"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ev_checkin` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `day_n` INT NOT NULL COMMENT '签到序号',
  `bundle_k` BIGINT NOT NULL COMMENT '签到奖励包',
  `fee_n` INT NOT NULL COMMENT '补签消耗',
  `lim_n` INT NOT NULL COMMENT '补签次数上限',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：签到补给与补签消耗';
INSERT INTO `sx_ev_checkin` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `day_n`, `bundle_k`, `fee_n`, `lim_n`) VALUES
(1, 61, 'V1.2', 1, 1, 1, 134, 147),
(2, 62, 'V1.2', 1, 2, 2, 147, 160),
(3, 63, 'V1.2', 1, 3, 3, 160, 173),
(4, 64, 'V1.2', 1, 4, 4, 173, 186),
(5, 65, 'V1.2', 1, 5, 5, 186, 199),
(6, 66, 'V1.2', 1, 6, 6, 199, 212),
(7, 67, 'V1.2', 1, 7, 7, 212, 225),
(8, 68, 'V1.2', 1, 8, 8, 225, 238),
(9, 69, 'V1.2', 1, 9, 9, 238, 251),
(10, 70, 'V1.2', 1, 10, 10, 251, 264),
(11, 71, 'V1.2', 1, 11, 11, 264, 277),
(12, 72, 'V1.2', 1, 12, 12, 277, 290);

-- @table {"simulated": true, "domain": "E", "category": "活动与赛季", "seed_kind": "main", "logical_relations": [{"column": "union_k", "target_table": "sx_sc_union", "target_column": "cfg_k", "optional_zero": false}, {"column": "item_k", "target_table": "sx_it_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ev_donate` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `union_k` BIGINT NOT NULL COMMENT '星盟规则键',
  `item_k` BIGINT NOT NULL COMMENT '捐献道具键',
  `need_n` INT NOT NULL COMMENT '捐献目标',
  `bundle_k` BIGINT NOT NULL COMMENT '完成奖励包',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：星盟协作活动捐献目标';
INSERT INTO `sx_ev_donate` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `union_k`, `item_k`, `need_n`, `bundle_k`) VALUES
(1, 61, 'V1.2', 1, 1, 1, 147, 1),
(2, 62, 'V1.2', 1, 2, 6, 160, 2),
(3, 63, 'V1.2', 1, 3, 11, 173, 3),
(4, 64, 'V1.2', 1, 4, 16, 186, 4),
(5, 65, 'V1.2', 1, 5, 21, 199, 5),
(6, 66, 'V1.2', 1, 6, 26, 212, 6),
(7, 67, 'V1.2', 1, 7, 31, 225, 7),
(8, 68, 'V1.2', 1, 8, 36, 238, 8),
(9, 69, 'V1.2', 1, 9, 41, 251, 9),
(10, 70, 'V1.2', 1, 10, 46, 264, 10),
(11, 71, 'V1.2', 1, 11, 3, 277, 11),
(12, 72, 'V1.2', 1, 12, 8, 290, 12);

-- @table {"simulated": true, "domain": "E", "category": "活动与赛季", "seed_kind": "detail", "logical_relations": [{"column": "free_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "paid_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "cfg_k", "target_table": "sx_ev_season", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ev_track` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `step_n` INT NOT NULL COMMENT '轨道等级',
  `xp_n` INT NOT NULL COMMENT '升级积分',
  `free_k` BIGINT NOT NULL COMMENT '免费轨道奖励包',
  `paid_k` BIGINT NOT NULL COMMENT '付费轨道奖励包',
  PRIMARY KEY (`cfg_k`, `step_n`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：赛季轨道等级奖励明细';
INSERT INTO `sx_ev_track` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `step_n`, `xp_n`, `free_k`, `paid_k`) VALUES
(1, 61, 'V1.2', 1, 1, 238, 1, 1),
(2, 62, 'V1.2', 1, 1, 251, 2, 2),
(3, 63, 'V1.2', 1, 1, 264, 3, 3),
(4, 64, 'V1.2', 1, 1, 277, 4, 4),
(5, 65, 'V1.2', 1, 1, 290, 5, 5),
(6, 66, 'V1.2', 1, 1, 303, 6, 6),
(7, 67, 'V1.2', 1, 1, 316, 7, 7),
(8, 68, 'V1.2', 1, 1, 329, 8, 8),
(9, 69, 'V1.2', 1, 1, 342, 9, 9),
(10, 70, 'V1.2', 1, 1, 355, 10, 10),
(11, 71, 'V1.2', 1, 1, 368, 11, 11),
(12, 72, 'V1.2', 1, 1, 381, 12, 12),
(1, 61, 'V1.2', 1, 2, 407, 1, 1),
(2, 62, 'V1.2', 1, 2, 420, 2, 2),
(3, 63, 'V1.2', 1, 2, 433, 3, 3),
(4, 64, 'V1.2', 1, 2, 446, 4, 4),
(5, 65, 'V1.2', 1, 2, 459, 5, 5),
(6, 66, 'V1.2', 1, 2, 472, 6, 6),
(7, 67, 'V1.2', 1, 2, 485, 7, 7),
(8, 68, 'V1.2', 1, 2, 498, 8, 8),
(9, 69, 'V1.2', 1, 2, 511, 9, 9),
(10, 70, 'V1.2', 1, 2, 524, 10, 10),
(11, 71, 'V1.2', 1, 2, 537, 11, 11),
(12, 72, 'V1.2', 1, 2, 550, 12, 12),
(1, 61, 'V1.2', 1, 3, 576, 1, 1),
(2, 62, 'V1.2', 1, 3, 589, 2, 2),
(3, 63, 'V1.2', 1, 3, 602, 3, 3),
(4, 64, 'V1.2', 1, 3, 615, 4, 4),
(5, 65, 'V1.2', 1, 3, 628, 5, 5),
(6, 66, 'V1.2', 1, 3, 641, 6, 6),
(7, 67, 'V1.2', 1, 3, 654, 7, 7),
(8, 68, 'V1.2', 1, 3, 667, 8, 8),
(9, 69, 'V1.2', 1, 3, 680, 9, 9),
(10, 70, 'V1.2', 1, 3, 693, 10, 10),
(11, 71, 'V1.2', 1, 3, 706, 11, 11),
(12, 72, 'V1.2', 1, 3, 719, 12, 12),
(1, 61, 'V1.2', 1, 4, 745, 1, 1),
(2, 62, 'V1.2', 1, 4, 758, 2, 2),
(3, 63, 'V1.2', 1, 4, 771, 3, 3),
(4, 64, 'V1.2', 1, 4, 784, 4, 4),
(5, 65, 'V1.2', 1, 4, 797, 5, 5),
(6, 66, 'V1.2', 1, 4, 810, 6, 6),
(7, 67, 'V1.2', 1, 4, 823, 7, 7),
(8, 68, 'V1.2', 1, 4, 836, 8, 8),
(9, 69, 'V1.2', 1, 4, 849, 9, 9),
(10, 70, 'V1.2', 1, 4, 862, 10, 10),
(11, 71, 'V1.2', 1, 4, 875, 11, 11),
(12, 72, 'V1.2', 1, 4, 888, 12, 12);
