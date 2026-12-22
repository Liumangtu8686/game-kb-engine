-- simulated: true；专用扩展控制表
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "K", "category": "专用扩展控制表", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ex_gray` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `slice_n` INT NOT NULL COMMENT '灰度分组',
  `ratio_bp` INT NOT NULL COMMENT '灰度万分比',
  `open_day` INT NOT NULL COMMENT '开服相对开放日',
  `on_b` TINYINT NOT NULL COMMENT '灰度开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：版本灰度人群与比例';
INSERT INTO `sx_ex_gray` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `slice_n`, `ratio_bp`, `open_day`, `on_b`) VALUES
(1, 61, 'V1.2', 1, 186, 1307, 1, 1),
(2, 62, 'V1.2', 1, 199, 1444, 2, 1),
(3, 63, 'V1.2', 1, 212, 1581, 3, 1),
(4, 64, 'V1.2', 1, 225, 1718, 4, 0),
(5, 65, 'V1.2', 1, 238, 1855, 5, 1),
(6, 66, 'V1.2', 1, 251, 1992, 6, 1),
(7, 67, 'V1.2', 1, 264, 2129, 7, 1),
(8, 68, 'V1.2', 1, 277, 2266, 8, 0),
(9, 69, 'V1.2', 1, 290, 2403, 9, 1),
(10, 70, 'V1.2', 1, 303, 2540, 10, 1),
(11, 71, 'V1.2', 1, 316, 2677, 11, 1),
(12, 72, 'V1.2', 1, 329, 2814, 12, 0);

-- @table {"simulated": true, "domain": "K", "category": "专用扩展控制表", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ex_route` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `shard_n` INT NOT NULL COMMENT '来源分片',
  `dest_n` INT NOT NULL COMMENT '目标分片',
  `begin_ts` BIGINT NOT NULL COMMENT '路由生效Unix秒',
  `close_ts` BIGINT NOT NULL COMMENT '路由结束Unix秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：跨服远征的星域路由';
INSERT INTO `sx_ex_route` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `shard_n`, `dest_n`, `begin_ts`, `close_ts`) VALUES
(1, 61, 'V1.2', 1, 56, 108, 1930435200, 1932289200),
(2, 62, 'V1.2', 1, 69, 121, 1930521600, 1932375600),
(3, 63, 'V1.2', 1, 82, 134, 1930608000, 1932462000),
(4, 64, 'V1.2', 1, 95, 147, 1930694400, 1932548400),
(5, 65, 'V1.2', 1, 108, 160, 1930780800, 1932634800),
(6, 66, 'V1.2', 1, 121, 173, 1930867200, 1932721200),
(7, 67, 'V1.2', 1, 134, 186, 1930953600, 1932807600),
(8, 68, 'V1.2', 1, 147, 199, 1931040000, 1932894000),
(9, 69, 'V1.2', 1, 160, 212, 1931126400, 1932980400),
(10, 70, 'V1.2', 1, 173, 225, 1931212800, 1933066800),
(11, 71, 'V1.2', 1, 186, 238, 1931299200, 1933153200),
(12, 72, 'V1.2', 1, 199, 251, 1931385600, 1933239600);

-- @table {"simulated": true, "domain": "K", "category": "专用扩展控制表", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_ex_gate` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `on_b` TINYINT NOT NULL COMMENT '功能开放开关',
  `need_lv` INT NOT NULL COMMENT '最低星港等级',
  `begin_ts` BIGINT NOT NULL COMMENT '生效Unix秒',
  `close_ts` BIGINT NOT NULL COMMENT '失效Unix秒',
  `gate_s` VARCHAR(64) NOT NULL COMMENT '原创功能键',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：动态功能门及绝对时间窗口';
INSERT INTO `sx_ex_gate` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `on_b`, `need_lv`, `begin_ts`, `close_ts`, `gate_s`) VALUES
(1, 61, 'V1.2', 1, 1, 1, 1930435200, 1932289200, 'cross_expedition'),
(2, 62, 'V1.2', 1, 1, 2, 1930521600, 1932375600, 'sector_access_2'),
(3, 63, 'V1.2', 1, 1, 3, 1930608000, 1932462000, 'sector_access_3'),
(4, 64, 'V1.2', 1, 0, 4, 1930694400, 1932548400, 'sector_access_4'),
(5, 65, 'V1.2', 1, 1, 1, 1930780800, 1932634800, 'sector_access_5'),
(6, 66, 'V1.2', 1, 1, 2, 1930867200, 1932721200, 'sector_access_6'),
(7, 67, 'V1.2', 1, 1, 3, 1930953600, 1932807600, 'sector_access_7'),
(8, 68, 'V1.2', 1, 0, 4, 1931040000, 1932894000, 'sector_access_8'),
(9, 69, 'V1.2', 1, 1, 1, 1931126400, 1932980400, 'sector_access_9'),
(10, 70, 'V1.2', 1, 1, 2, 1931212800, 1933066800, 'sector_access_10'),
(11, 71, 'V1.2', 1, 1, 3, 1931299200, 1933153200, 'sector_access_11'),
(12, 72, 'V1.2', 1, 0, 4, 1931385600, 1933239600, 'sector_access_12');
