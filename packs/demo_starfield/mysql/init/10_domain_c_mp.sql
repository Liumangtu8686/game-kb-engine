-- simulated: true；地图与资源采集
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "C", "category": "地图与资源采集", "seed_kind": "main", "logical_relations": [{"column": "route_k", "target_table": "sx_ex_route", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_mp_sector` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `radius_n` INT NOT NULL COMMENT '星区半径',
  `unlock_n` INT NOT NULL COMMENT '星港等级门槛',
  `route_k` BIGINT NOT NULL COMMENT '跨区路由键',
  `on_b` TINYINT NOT NULL COMMENT '星区开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：星区规模与航线开放';
INSERT INTO `sx_mp_sector` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `radius_n`, `unlock_n`, `route_k`, `on_b`) VALUES
(1, 85, 'V1.2', 1, 199, 1, 1, 1),
(2, 86, 'V1.2', 1, 212, 2, 2, 1),
(3, 87, 'V1.2', 1, 225, 3, 3, 1),
(4, 88, 'V1.2', 1, 238, 4, 4, 0),
(5, 89, 'V1.2', 1, 251, 1, 5, 1),
(6, 90, 'V1.2', 1, 264, 2, 6, 1),
(7, 91, 'V1.2', 1, 277, 3, 7, 1),
(8, 92, 'V1.2', 1, 290, 4, 8, 0),
(9, 93, 'V1.2', 1, 303, 1, 9, 1),
(10, 94, 'V1.2', 1, 316, 2, 10, 1),
(11, 95, 'V1.2', 1, 329, 3, 11, 1),
(12, 96, 'V1.2', 1, 342, 4, 12, 0);

-- @table {"simulated": true, "domain": "C", "category": "地图与资源采集", "seed_kind": "main", "logical_relations": [{"column": "sector_k", "target_table": "sx_mp_sector", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_mp_node` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `sector_k` BIGINT NOT NULL COMMENT '所属星区键',
  `yield_n` INT NOT NULL COMMENT '单周期资源产量',
  `cap_n` INT NOT NULL COMMENT '节点资源容量',
  `rf_s` INT NOT NULL COMMENT '节点刷新秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：资源节点容量与刷新';
INSERT INTO `sx_mp_node` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `sector_k`, `yield_n`, `cap_n`, `rf_s`) VALUES
(1, 85, 'V1.2', 1, 1, 389, 30, 1680),
(2, 86, 'V1.2', 1, 2, 121, 43, 1770),
(3, 87, 'V1.2', 1, 3, 134, 56, 1860),
(4, 88, 'V1.2', 1, 4, 147, 69, 1950),
(5, 89, 'V1.2', 1, 5, 160, 82, 2040),
(6, 90, 'V1.2', 1, 6, 173, 95, 2130),
(7, 91, 'V1.2', 1, 7, 186, 108, 2220),
(8, 92, 'V1.2', 1, 8, 199, 121, 2310),
(9, 93, 'V1.2', 1, 9, 212, 134, 2400),
(10, 94, 'V1.2', 1, 10, 225, 147, 2490),
(11, 95, 'V1.2', 1, 11, 238, 160, 2580),
(12, 96, 'V1.2', 1, 12, 251, 173, 2670);

-- @table {"simulated": true, "domain": "C", "category": "地图与资源采集", "seed_kind": "main", "logical_relations": [{"column": "node_k", "target_table": "sx_mp_node", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_mp_gather` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `node_k` BIGINT NOT NULL COMMENT '资源节点键',
  `speed_n` INT NOT NULL COMMENT '单位周期采集量',
  `load_n` INT NOT NULL COMMENT '舰队负载',
  `tick_s` INT NOT NULL COMMENT '采集周期秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：采集队列负载与速度';
INSERT INTO `sx_mp_gather` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `node_k`, `speed_n`, `load_n`, `tick_s`) VALUES
(1, 85, 'V1.2', 1, 1, 147, 225, 1590),
(2, 86, 'V1.2', 1, 2, 160, 238, 1680),
(3, 87, 'V1.2', 1, 3, 173, 251, 1770),
(4, 88, 'V1.2', 1, 4, 186, 264, 1860),
(5, 89, 'V1.2', 1, 5, 199, 277, 1950),
(6, 90, 'V1.2', 1, 6, 212, 290, 2040),
(7, 91, 'V1.2', 1, 7, 225, 303, 2130),
(8, 92, 'V1.2', 1, 8, 238, 316, 2220),
(9, 93, 'V1.2', 1, 9, 251, 329, 2310),
(10, 94, 'V1.2', 1, 10, 264, 342, 2400),
(11, 95, 'V1.2', 1, 11, 277, 355, 2490),
(12, 96, 'V1.2', 1, 12, 290, 368, 2580);

-- @table {"simulated": true, "domain": "C", "category": "地图与资源采集", "seed_kind": "main", "logical_relations": [{"column": "sector_k", "target_table": "sx_mp_sector", "target_column": "cfg_k", "optional_zero": false}, {"column": "pool_k", "target_table": "sx_rw_pool", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_mp_npc` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `sector_k` BIGINT NOT NULL COMMENT '星区键',
  `atk_n` INT NOT NULL COMMENT '守军攻击',
  `hp_n` INT NOT NULL COMMENT '守军耐久',
  `pool_k` BIGINT NOT NULL COMMENT '掉落池键',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：野外守军强度与战利品';
INSERT INTO `sx_mp_npc` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `sector_k`, `atk_n`, `hp_n`, `pool_k`) VALUES
(1, 85, 'V1.2', 1, 1, 199, 173, 1),
(2, 86, 'V1.2', 1, 2, 212, 186, 2),
(3, 87, 'V1.2', 1, 3, 225, 199, 3),
(4, 88, 'V1.2', 1, 4, 238, 212, 4),
(5, 89, 'V1.2', 1, 5, 251, 225, 5),
(6, 90, 'V1.2', 1, 6, 264, 238, 6),
(7, 91, 'V1.2', 1, 7, 277, 251, 7),
(8, 92, 'V1.2', 1, 8, 290, 264, 8),
(9, 93, 'V1.2', 1, 9, 303, 277, 9),
(10, 94, 'V1.2', 1, 10, 316, 290, 10),
(11, 95, 'V1.2', 1, 11, 329, 303, 11),
(12, 96, 'V1.2', 1, 12, 342, 316, 12);

-- @table {"simulated": true, "domain": "C", "category": "地图与资源采集", "seed_kind": "main", "logical_relations": [{"column": "sector_k", "target_table": "sx_mp_sector", "target_column": "cfg_k", "optional_zero": false}, {"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "skill_k", "target_table": "sx_sk_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "effect_k", "target_table": "sx_sk_effect", "target_column": "cfg_k", "optional_zero": false}, {"column": "pool_k", "target_table": "sx_rw_pool", "target_column": "cfg_k", "optional_zero": false}, {"column": "mail_k", "target_table": "sx_sc_mail", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "reward_s", "target_table": "sx_it_core", "target_column": "cfg_k", "encoding": "reward_v1"}]}
CREATE TABLE `sx_mp_boss` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `sector_k` BIGINT NOT NULL COMMENT '首领星区',
  `rf_s` INT NOT NULL COMMENT '首领刷新秒',
  `hp_n` BIGINT NOT NULL COMMENT '首领耐久',
  `bundle_k` BIGINT NOT NULL COMMENT '参与奖励包',
  `on_b` TINYINT NOT NULL COMMENT '世界首领开关',
  `def_n` INT NOT NULL COMMENT '首领防御',
  `rage_n` INT NOT NULL COMMENT '狂暴阈值',
  `phase_n` INT NOT NULL COMMENT '阶段数',
  `round_n` INT NOT NULL COMMENT '回合上限',
  `cap_n` INT NOT NULL COMMENT '同时集结上限',
  `cd_s` INT NOT NULL COMMENT '重复挑战冷却秒',
  `need_lv` INT NOT NULL COMMENT '参与等级',
  `begin_ts` BIGINT NOT NULL COMMENT '首领窗口开始Unix秒',
  `close_ts` BIGINT NOT NULL COMMENT '首领窗口结束Unix秒',
  `skill_k` BIGINT NOT NULL COMMENT '首领技能键',
  `effect_k` BIGINT NOT NULL COMMENT '环境效果键',
  `pool_k` BIGINT NOT NULL COMMENT '首领掉落池',
  `mail_k` BIGINT NOT NULL COMMENT '结算邮件键',
  `scout_b` TINYINT NOT NULL COMMENT '可侦察',
  `join_s` VARCHAR(240) NOT NULL COMMENT '集结参与条件串',
  `reward_s` TEXT NOT NULL COMMENT '参与奖励串',
  `rank_e` INT NOT NULL COMMENT '伤害排名方式',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：世界首领刷新与协作入口';
INSERT INTO `sx_mp_boss` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `sector_k`, `rf_s`, `hp_n`, `bundle_k`, `on_b`, `def_n`, `rage_n`, `phase_n`, `round_n`, `cap_n`, `cd_s`, `need_lv`, `begin_ts`, `close_ts`, `skill_k`, `effect_k`, `pool_k`, `mail_k`, `scout_b`, `join_s`, `reward_s`, `rank_e`) VALUES
(1, 85, 'V1.2', 1, 1, 1680, 160, 1, 1, 186, 95, 30, 108, 30, 1680, 1, 1930435200, 1932289200, 1, 1, 1, 1, 1, 'port>=1&step>=1', 'item:1*3|item:12*5', 2),
(2, 86, 'V1.2', 1, 2, 1770, 173, 2, 1, 199, 108, 43, 121, 43, 1770, 2, 1930521600, 1932375600, 2, 2, 2, 2, 1, 'port>=2&step>=2', 'item:2*4|item:13*6', 5),
(3, 87, 'V1.2', 1, 3, 1860, 186, 3, 1, 212, 121, 56, 134, 56, 1860, 3, 1930608000, 1932462000, 3, 3, 3, 3, 1, 'port>=3&step>=3', 'item:3*5|item:14*7', 8),
(4, 88, 'V1.2', 1, 4, 1950, 199, 4, 0, 225, 134, 69, 147, 69, 1950, 4, 1930694400, 1932548400, 4, 4, 4, 4, 0, 'port>=4&step>=4', 'item:4*6|item:15*8', 2),
(5, 89, 'V1.2', 1, 5, 2040, 212, 5, 1, 238, 147, 82, 160, 82, 2040, 1, 1930780800, 1932634800, 5, 5, 5, 5, 1, 'port>=1&step>=1', 'item:5*7|item:16*9', 5),
(6, 90, 'V1.2', 1, 6, 2130, 225, 6, 1, 251, 160, 95, 173, 95, 2130, 2, 1930867200, 1932721200, 6, 6, 6, 6, 1, 'port>=2&step>=2', 'item:6*8|item:17*10', 8),
(7, 91, 'V1.2', 1, 7, 2220, 238, 7, 1, 264, 173, 108, 186, 108, 2220, 3, 1930953600, 1932807600, 7, 7, 7, 7, 1, 'port>=3&step>=3', 'item:7*9|item:18*11', 2),
(8, 92, 'V1.2', 1, 8, 2310, 251, 8, 0, 277, 186, 121, 199, 121, 2310, 4, 1931040000, 1932894000, 8, 8, 8, 8, 0, 'port>=4&step>=4', 'item:8*10|item:19*12', 5),
(9, 93, 'V1.2', 1, 9, 2400, 264, 9, 1, 290, 199, 134, 212, 134, 2400, 1, 1931126400, 1932980400, 9, 9, 9, 9, 1, 'port>=1&step>=1', 'item:9*11|item:20*13', 8),
(10, 94, 'V1.2', 1, 10, 2490, 277, 10, 1, 303, 212, 147, 225, 147, 2490, 2, 1931212800, 1933066800, 10, 10, 10, 10, 1, 'port>=2&step>=2', 'item:10*12|item:21*14', 2),
(11, 95, 'V1.2', 1, 11, 2580, 290, 11, 1, 316, 225, 160, 238, 160, 2580, 3, 1931299200, 1933153200, 11, 11, 11, 11, 1, 'port>=3&step>=3', 'item:11*13|item:22*15', 5),
(12, 96, 'V1.2', 1, 12, 2670, 303, 12, 0, 329, 238, 173, 251, 173, 2670, 4, 1931385600, 1933239600, 12, 12, 12, 12, 0, 'port>=4&step>=4', 'item:12*14|item:23*16', 8);

-- @table {"simulated": true, "domain": "C", "category": "地图与资源采集", "seed_kind": "main", "logical_relations": [{"column": "sector_k", "target_table": "sx_mp_sector", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_mp_probe` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `sector_k` BIGINT NOT NULL COMMENT '目标星区键',
  `cd_s` INT NOT NULL COMMENT '侦察冷却秒',
  `ttl_s` INT NOT NULL COMMENT '情报有效秒',
  `fee_n` INT NOT NULL COMMENT '侦察消耗',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：星图侦察冷却与情报时效';
INSERT INTO `sx_mp_probe` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `sector_k`, `cd_s`, `ttl_s`, `fee_n`) VALUES
(1, 85, 'V1.2', 1, 1, 1230, 1680, 134),
(2, 86, 'V1.2', 1, 2, 1320, 1770, 147),
(3, 87, 'V1.2', 1, 3, 1410, 1860, 160),
(4, 88, 'V1.2', 1, 4, 1500, 1950, 173),
(5, 89, 'V1.2', 1, 5, 1590, 2040, 186),
(6, 90, 'V1.2', 1, 6, 1680, 2130, 199),
(7, 91, 'V1.2', 1, 7, 1770, 2220, 212),
(8, 92, 'V1.2', 1, 8, 1860, 2310, 225),
(9, 93, 'V1.2', 1, 9, 1950, 2400, 238),
(10, 94, 'V1.2', 1, 10, 2040, 2490, 251),
(11, 95, 'V1.2', 1, 11, 2130, 2580, 264),
(12, 96, 'V1.2', 1, 12, 2220, 2670, 277);

-- @table {"simulated": true, "domain": "C", "category": "地图与资源采集", "seed_kind": "main", "logical_relations": [{"column": "sector_k", "target_table": "sx_mp_sector", "target_column": "cfg_k", "optional_zero": false}, {"column": "effect_k", "target_table": "sx_sk_effect", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_mp_weather` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `sector_k` BIGINT NOT NULL COMMENT '星区键',
  `span_s` INT NOT NULL COMMENT '环境持续秒',
  `effect_k` BIGINT NOT NULL COMMENT '环境效果键',
  `speed_pm` INT NOT NULL COMMENT '航行速度千分比',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：星区环境周期与效果';
INSERT INTO `sx_mp_weather` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `sector_k`, `span_s`, `effect_k`, `speed_pm`) VALUES
(1, 85, 'V1.2', 1, 1, 510, 1, 974),
(2, 86, 'V1.2', 1, 2, 600, 2, 993),
(3, 87, 'V1.2', 1, 3, 690, 3, 1012),
(4, 88, 'V1.2', 1, 4, 780, 4, 1031),
(5, 89, 'V1.2', 1, 5, 870, 5, 1050),
(6, 90, 'V1.2', 1, 6, 960, 6, 1069),
(7, 91, 'V1.2', 1, 7, 1050, 7, 1088),
(8, 92, 'V1.2', 1, 8, 1140, 8, 1107),
(9, 93, 'V1.2', 1, 9, 1230, 9, 1126),
(10, 94, 'V1.2', 1, 10, 1320, 10, 1145),
(11, 95, 'V1.2', 1, 11, 1410, 11, 1164),
(12, 96, 'V1.2', 1, 12, 1500, 12, 1183);
