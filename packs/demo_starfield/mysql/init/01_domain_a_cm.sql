-- simulated: true；商业化/礼包与商城
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "main", "logical_relations": [{"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "mail_k", "target_table": "sx_sc_mail", "target_column": "cfg_k", "optional_zero": false}, {"column": "route_k", "target_table": "sx_ex_route", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "reward_s", "target_table": "sx_it_core", "target_column": "cfg_k", "encoding": "reward_v1"}]}
CREATE TABLE `sx_cm_offer` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `fen_n` INT NOT NULL COMMENT '售价分',
  `bundle_k` BIGINT NOT NULL COMMENT '奖励包键',
  `coin_e` INT NOT NULL COMMENT '支付币种枚举',
  `on_b` TINYINT NOT NULL COMMENT '上架开关',
  `badge_e` INT NOT NULL COMMENT '促销徽记',
  `sort_n` INT NOT NULL COMMENT '货架顺序',
  `need_lv` INT NOT NULL COMMENT '星港门槛',
  `open_day` INT NOT NULL COMMENT '开服开放日',
  `begin_ts` BIGINT NOT NULL COMMENT '销售开始Unix秒',
  `close_ts` BIGINT NOT NULL COMMENT '销售结束Unix秒',
  `tax_pm` INT NOT NULL COMMENT '展示含税千分比',
  `bonus_bp` INT NOT NULL COMMENT '赠送倍率万分比',
  `first_b` TINYINT NOT NULL COMMENT '首购标记',
  `refund_b` TINYINT NOT NULL COMMENT '允许补发',
  `mail_k` BIGINT NOT NULL COMMENT '投递邮件键',
  `cap_n` INT NOT NULL COMMENT '库存上限',
  `route_k` BIGINT NOT NULL COMMENT '跨服路由键',
  `sku_s` VARCHAR(64) NOT NULL COMMENT '原创货号',
  `need_s` VARCHAR(240) NOT NULL COMMENT '购买前置串',
  `reward_s` TEXT NOT NULL COMMENT '奖励说明串',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：星港直售礼包定价与所属奖励包';
INSERT INTO `sx_cm_offer` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `fen_n`, `bundle_k`, `coin_e`, `on_b`, `badge_e`, `sort_n`, `need_lv`, `open_day`, `begin_ts`, `close_ts`, `tax_pm`, `bonus_bp`, `first_b`, `refund_b`, `mail_k`, `cap_n`, `route_k`, `sku_s`, `need_s`, `reward_s`) VALUES
(1, 49, 'V1.2', 1, 2300, 1, 41, 1, 2, 95, 1, 1, 1930435200, 1932289200, 860, 1992, 1, 1, 1, 160, 1, 'ORBIT-OFFER-001', 'port>=1&step>=1', 'item:1*3|item:12*5'),
(2, 50, 'V1.2', 1, 4100, 2, 41, 1, 5, 108, 2, 2, 1930521600, 1932375600, 879, 2129, 1, 1, 2, 173, 2, 'ORBIT-OFFER-002', 'port>=2&step>=2', 'item:2*4|item:13*6'),
(3, 51, 'V1.2', 1, 6800, 3, 41, 1, 8, 121, 3, 3, 1930608000, 1932462000, 898, 2266, 1, 1, 3, 186, 3, 'ORBIT-OFFER-003', 'port>=3&step>=3', 'item:3*5|item:14*7'),
(4, 52, 'V1.2', 1, 7100, 4, 41, 0, 2, 134, 4, 4, 1930694400, 1932548400, 917, 2403, 0, 0, 4, 199, 4, 'ORBIT-OFFER-004', 'port>=4&step>=4', 'item:4*6|item:15*8'),
(5, 53, 'V1.2', 1, 7400, 5, 41, 1, 5, 147, 1, 5, 1930780800, 1932634800, 936, 2540, 1, 1, 5, 212, 5, 'ORBIT-OFFER-005', 'port>=1&step>=1', 'item:5*7|item:16*9'),
(6, 54, 'V1.2', 1, 7700, 6, 41, 1, 8, 160, 2, 6, 1930867200, 1932721200, 955, 2677, 1, 1, 6, 225, 6, 'ORBIT-OFFER-006', 'port>=2&step>=2', 'item:6*8|item:17*10'),
(7, 55, 'V1.2', 1, 8000, 7, 41, 1, 2, 173, 3, 7, 1930953600, 1932807600, 974, 2814, 1, 1, 7, 238, 7, 'ORBIT-OFFER-007', 'port>=3&step>=3', 'item:7*9|item:18*11'),
(8, 56, 'V1.2', 1, 8300, 8, 41, 0, 5, 186, 4, 8, 1931040000, 1932894000, 993, 2951, 0, 0, 8, 251, 8, 'ORBIT-OFFER-008', 'port>=4&step>=4', 'item:8*10|item:19*12'),
(9, 57, 'V1.2', 1, 8600, 9, 41, 1, 8, 199, 1, 9, 1931126400, 1932980400, 1012, 3088, 1, 1, 9, 264, 9, 'ORBIT-OFFER-009', 'port>=1&step>=1', 'item:9*11|item:20*13'),
(10, 58, 'V1.2', 1, 8900, 10, 41, 1, 2, 212, 2, 10, 1931212800, 1933066800, 1031, 3225, 1, 1, 10, 277, 10, 'ORBIT-OFFER-010', 'port>=2&step>=2', 'item:10*12|item:21*14'),
(11, 59, 'V1.2', 1, 9200, 11, 41, 1, 5, 225, 3, 11, 1931299200, 1933153200, 1050, 3362, 1, 1, 11, 290, 11, 'ORBIT-OFFER-011', 'port>=3&step>=3', 'item:11*13|item:22*15'),
(12, 60, 'V1.2', 1, 9500, 12, 41, 0, 8, 238, 4, 12, 1931385600, 1933239600, 1069, 3499, 0, 0, 12, 303, 12, 'ORBIT-OFFER-012', 'port>=4&step>=4', 'item:12*14|item:23*16');

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "main", "logical_relations": [{"column": "offer_k", "target_table": "sx_cm_offer", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_cm_shelf` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `rf_s` INT NOT NULL COMMENT '轮换间隔秒',
  `slot_n` INT NOT NULL COMMENT '展示格数',
  `offer_k` BIGINT NOT NULL COMMENT '直售礼包键',
  `on_b` TINYINT NOT NULL COMMENT '货架开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：货架轮换与展示容量';
INSERT INTO `sx_cm_shelf` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `rf_s`, `slot_n`, `offer_k`, `on_b`) VALUES
(1, 49, 'V1.2', 1, 9900, 238, 1, 1),
(2, 50, 'V1.2', 1, 1140, 251, 2, 1),
(3, 51, 'V1.2', 1, 1230, 264, 3, 1),
(4, 52, 'V1.2', 1, 1320, 277, 4, 0),
(5, 53, 'V1.2', 1, 1410, 290, 5, 1),
(6, 54, 'V1.2', 1, 1500, 303, 6, 1),
(7, 55, 'V1.2', 1, 1590, 316, 7, 1),
(8, 56, 'V1.2', 1, 1680, 329, 8, 0),
(9, 57, 'V1.2', 1, 1770, 342, 9, 1),
(10, 58, 'V1.2', 1, 1860, 355, 1, 1),
(11, 59, 'V1.2', 1, 1950, 368, 2, 1),
(12, 60, 'V1.2', 1, 2040, 381, 3, 0);

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "main", "logical_relations": [{"column": "offer_k", "target_table": "sx_cm_offer", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_cm_quota` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `offer_k` BIGINT NOT NULL COMMENT '直售礼包键',
  `lim_n` INT NOT NULL COMMENT '单周期限购次数',
  `span_s` INT NOT NULL COMMENT '购买周期秒',
  `rule_e` INT NOT NULL COMMENT '重置方式',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：直售礼包分周期购买配额';
INSERT INTO `sx_cm_quota` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `offer_k`, `lim_n`, `span_s`, `rule_e`) VALUES
(1, 49, 'V1.2', 1, 1, 7, 1410, 19),
(2, 50, 'V1.2', 1, 2, 3, 1500, 43),
(3, 51, 'V1.2', 1, 3, 238, 1590, 67),
(4, 52, 'V1.2', 1, 4, 251, 1680, 19),
(5, 53, 'V1.2', 1, 5, 264, 1770, 43),
(6, 54, 'V1.2', 1, 6, 277, 1860, 67),
(7, 55, 'V1.2', 1, 7, 290, 1950, 19),
(8, 56, 'V1.2', 1, 8, 303, 2040, 43),
(9, 57, 'V1.2', 1, 9, 316, 2130, 67),
(10, 58, 'V1.2', 1, 10, 329, 2220, 19),
(11, 59, 'V1.2', 1, 11, 342, 2310, 43),
(12, 60, 'V1.2', 1, 12, 355, 2400, 67);

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "main", "logical_relations": [{"column": "offer_k", "target_table": "sx_cm_offer", "target_column": "cfg_k", "optional_zero": false}, {"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "prior_k", "target_table": "sx_cm_offer", "target_column": "cfg_k", "optional_zero": true}]}
CREATE TABLE `sx_cm_chain` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `offer_k` BIGINT NOT NULL COMMENT '直售礼包键',
  `prior_k` BIGINT NOT NULL COMMENT '上一阶段礼包键',
  `unlock_n` INT NOT NULL COMMENT '解锁购买进度',
  `bundle_k` BIGINT NOT NULL COMMENT '阶段奖励包',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：递进礼包阶段解锁';
INSERT INTO `sx_cm_chain` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `offer_k`, `prior_k`, `unlock_n`, `bundle_k`) VALUES
(1, 49, 'V1.2', 1, 1, 0, 1, 1),
(2, 50, 'V1.2', 1, 2, 1, 2, 2),
(3, 51, 'V1.2', 1, 3, 2, 3, 3),
(4, 52, 'V1.2', 1, 4, 3, 4, 4),
(5, 53, 'V1.2', 1, 5, 4, 1, 5),
(6, 54, 'V1.2', 1, 6, 5, 2, 6),
(7, 55, 'V1.2', 1, 7, 6, 3, 7),
(8, 56, 'V1.2', 1, 8, 7, 4, 8),
(9, 57, 'V1.2', 1, 9, 8, 1, 9),
(10, 58, 'V1.2', 1, 10, 9, 2, 10),
(11, 59, 'V1.2', 1, 11, 10, 3, 11),
(12, 60, 'V1.2', 1, 12, 11, 4, 12);

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "main", "logical_relations": [{"column": "daily_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_cm_sub` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `span_s` INT NOT NULL COMMENT '订阅持续秒',
  `daily_k` BIGINT NOT NULL COMMENT '每日奖励包',
  `fen_n` INT NOT NULL COMMENT '订阅价格分',
  `lim_n` INT NOT NULL COMMENT '同时生效上限',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：订阅权益持续时长与每日领取';
INSERT INTO `sx_cm_sub` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `span_s`, `daily_k`, `fen_n`, `lim_n`) VALUES
(1, 49, 'V1.2', 1, 1140, 1, 2300, 173),
(2, 50, 'V1.2', 1, 1230, 2, 2600, 186),
(3, 51, 'V1.2', 1, 1320, 3, 2900, 199),
(4, 52, 'V1.2', 1, 1410, 4, 3200, 212),
(5, 53, 'V1.2', 1, 1500, 5, 3500, 225),
(6, 54, 'V1.2', 1, 1590, 6, 3800, 238),
(7, 55, 'V1.2', 1, 1680, 7, 4100, 251),
(8, 56, 'V1.2', 1, 1770, 8, 4400, 264),
(9, 57, 'V1.2', 1, 1860, 9, 4700, 277),
(10, 58, 'V1.2', 1, 1950, 10, 5000, 290),
(11, 59, 'V1.2', 1, 2040, 11, 5300, 303),
(12, 60, 'V1.2', 1, 2130, 12, 5600, 316);

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "main", "logical_relations": [{"column": "season_k", "target_table": "sx_ev_season", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_cm_pass` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `season_k` BIGINT NOT NULL COMMENT '赛季键',
  `fen_n` INT NOT NULL COMMENT '轨道解锁价格分',
  `track_n` INT NOT NULL COMMENT '轨道标记',
  `tier_e` INT NOT NULL COMMENT '付费档位',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：赛季付费轨道解锁';
INSERT INTO `sx_cm_pass` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `season_k`, `fen_n`, `track_n`, `tier_e`) VALUES
(1, 49, 'V1.2', 1, 1, 4400, 1, 2),
(2, 50, 'V1.2', 1, 2, 4700, 2, 5),
(3, 51, 'V1.2', 1, 3, 5000, 1, 8),
(4, 52, 'V1.2', 1, 4, 5300, 2, 2),
(5, 53, 'V1.2', 1, 5, 5600, 1, 5),
(6, 54, 'V1.2', 1, 6, 5900, 2, 8),
(7, 55, 'V1.2', 1, 7, 6200, 1, 2),
(8, 56, 'V1.2', 1, 8, 6500, 2, 5),
(9, 57, 'V1.2', 1, 9, 6800, 1, 8),
(10, 58, 'V1.2', 1, 10, 7100, 2, 2),
(11, 59, 'V1.2', 1, 11, 7400, 1, 5),
(12, 60, 'V1.2', 1, 12, 7700, 2, 8);

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "main", "logical_relations": [{"column": "offer_k", "target_table": "sx_cm_offer", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_cm_coupon` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `offer_k` BIGINT NOT NULL COMMENT '适用礼包键',
  `cut_fen` INT NOT NULL COMMENT '抵扣金额分',
  `floor_fen` INT NOT NULL COMMENT '最低订单分',
  `ttl_s` INT NOT NULL COMMENT '领取有效秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：折扣券适用商品与门槛';
INSERT INTO `sx_cm_coupon` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `offer_k`, `cut_fen`, `floor_fen`, `ttl_s`) VALUES
(1, 49, 'V1.2', 1, 1, 4700, 2600, 960),
(2, 50, 'V1.2', 1, 2, 5000, 2900, 1050),
(3, 51, 'V1.2', 1, 3, 5300, 3200, 1140),
(4, 52, 'V1.2', 1, 4, 5600, 3500, 1230),
(5, 53, 'V1.2', 1, 5, 5900, 3800, 1320),
(6, 54, 'V1.2', 1, 6, 6200, 4100, 1410),
(7, 55, 'V1.2', 1, 7, 6500, 4400, 1500),
(8, 56, 'V1.2', 1, 8, 6800, 4700, 1590),
(9, 57, 'V1.2', 1, 9, 7100, 5000, 1680),
(10, 58, 'V1.2', 1, 10, 7400, 5300, 1770),
(11, 59, 'V1.2', 1, 11, 7700, 5600, 1860),
(12, 60, 'V1.2', 1, 12, 8000, 5900, 1950);

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "detail", "logical_relations": [{"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_cm_vip` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `step_n` INT NOT NULL COMMENT '特权等级',
  `need_n` INT NOT NULL COMMENT '所需累计积分',
  `rf_s` INT NOT NULL COMMENT '权益刷新秒',
  `bundle_k` BIGINT NOT NULL COMMENT '等级奖励包',
  PRIMARY KEY (`cfg_k`, `step_n`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：航商特权等级与积分门槛';
INSERT INTO `sx_cm_vip` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `step_n`, `need_n`, `rf_s`, `bundle_k`) VALUES
(1, 49, 'V1.2', 1, 1, 82, 330, 1),
(2, 50, 'V1.2', 1, 1, 95, 420, 2),
(3, 51, 'V1.2', 1, 1, 108, 510, 3),
(4, 52, 'V1.2', 1, 1, 121, 600, 4),
(5, 53, 'V1.2', 1, 1, 134, 690, 5),
(6, 54, 'V1.2', 1, 1, 147, 780, 6),
(7, 55, 'V1.2', 1, 1, 160, 870, 7),
(8, 56, 'V1.2', 1, 1, 173, 960, 8),
(9, 57, 'V1.2', 1, 1, 186, 1050, 9),
(10, 58, 'V1.2', 1, 1, 199, 1140, 10),
(11, 59, 'V1.2', 1, 1, 212, 1230, 11),
(12, 60, 'V1.2', 1, 1, 225, 1320, 12),
(1, 49, 'V1.2', 1, 2, 251, 1410, 1),
(2, 50, 'V1.2', 1, 2, 264, 1500, 2),
(3, 51, 'V1.2', 1, 2, 277, 1590, 3),
(4, 52, 'V1.2', 1, 2, 290, 1680, 4),
(5, 53, 'V1.2', 1, 2, 303, 1770, 5),
(6, 54, 'V1.2', 1, 2, 316, 1860, 6),
(7, 55, 'V1.2', 1, 2, 329, 1950, 7),
(8, 56, 'V1.2', 1, 2, 342, 2040, 8),
(9, 57, 'V1.2', 1, 2, 355, 2130, 9),
(10, 58, 'V1.2', 1, 2, 368, 2220, 10),
(11, 59, 'V1.2', 1, 2, 381, 2310, 11),
(12, 60, 'V1.2', 1, 2, 394, 2400, 12),
(1, 49, 'V1.2', 1, 3, 420, 2490, 1),
(2, 50, 'V1.2', 1, 3, 433, 2580, 2),
(3, 51, 'V1.2', 1, 3, 446, 2670, 3),
(4, 52, 'V1.2', 1, 3, 459, 2760, 4),
(5, 53, 'V1.2', 1, 3, 472, 2850, 5),
(6, 54, 'V1.2', 1, 3, 485, 2940, 6),
(7, 55, 'V1.2', 1, 3, 498, 3030, 7),
(8, 56, 'V1.2', 1, 3, 511, 3120, 8),
(9, 57, 'V1.2', 1, 3, 524, 3210, 9),
(10, 58, 'V1.2', 1, 3, 537, 3300, 10),
(11, 59, 'V1.2', 1, 3, 550, 3390, 11),
(12, 60, 'V1.2', 1, 3, 563, 3480, 12),
(1, 49, 'V1.2', 1, 4, 589, 3570, 1),
(2, 50, 'V1.2', 1, 4, 602, 3660, 2),
(3, 51, 'V1.2', 1, 4, 615, 3750, 3),
(4, 52, 'V1.2', 1, 4, 628, 3840, 4),
(5, 53, 'V1.2', 1, 4, 641, 3930, 5),
(6, 54, 'V1.2', 1, 4, 654, 4020, 6),
(7, 55, 'V1.2', 1, 4, 667, 4110, 7),
(8, 56, 'V1.2', 1, 4, 680, 4200, 8),
(9, 57, 'V1.2', 1, 4, 693, 4290, 9),
(10, 58, 'V1.2', 1, 4, 706, 4380, 10),
(11, 59, 'V1.2', 1, 4, 719, 4470, 11),
(12, 60, 'V1.2', 1, 4, 732, 4560, 12);

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "main", "logical_relations": [{"column": "effect_k", "target_table": "sx_sk_effect", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_cm_vipfx` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `vip_k` BIGINT NOT NULL COMMENT '特权规则键',
  `effect_k` BIGINT NOT NULL COMMENT '效果键',
  `gain_pm` INT NOT NULL COMMENT '效果千分比',
  `on_b` TINYINT NOT NULL COMMENT '效果开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：特权等级功能效果';
INSERT INTO `sx_cm_vipfx` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `vip_k`, `effect_k`, `gain_pm`, `on_b`) VALUES
(1, 49, 'V1.2', 1, 160, 1, 670, 1),
(2, 50, 'V1.2', 1, 173, 2, 689, 1),
(3, 51, 'V1.2', 1, 186, 3, 708, 1),
(4, 52, 'V1.2', 1, 199, 4, 727, 0),
(5, 53, 'V1.2', 1, 212, 5, 746, 1),
(6, 54, 'V1.2', 1, 225, 6, 765, 1),
(7, 55, 'V1.2', 1, 238, 7, 784, 1),
(8, 56, 'V1.2', 1, 251, 8, 803, 0),
(9, 57, 'V1.2', 1, 264, 9, 822, 1),
(10, 58, 'V1.2', 1, 277, 10, 841, 1),
(11, 59, 'V1.2', 1, 290, 11, 860, 1),
(12, 60, 'V1.2', 1, 303, 12, 879, 0);

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "main", "logical_relations": [{"column": "offer_k", "target_table": "sx_cm_offer", "target_column": "cfg_k", "optional_zero": false}, {"column": "gift_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_cm_intro` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `offer_k` BIGINT NOT NULL COMMENT '首购礼包键',
  `gift_k` BIGINT NOT NULL COMMENT '赠礼奖励包',
  `days_n` INT NOT NULL COMMENT '发放天数',
  `on_b` TINYINT NOT NULL COMMENT '首购开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：新航线首购赠礼';
INSERT INTO `sx_cm_intro` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `offer_k`, `gift_k`, `days_n`, `on_b`) VALUES
(1, 49, 'V1.2', 1, 1, 1, 134, 1),
(2, 50, 'V1.2', 1, 2, 2, 147, 1),
(3, 51, 'V1.2', 1, 3, 3, 160, 1),
(4, 52, 'V1.2', 1, 4, 4, 173, 0),
(5, 53, 'V1.2', 1, 5, 5, 186, 1),
(6, 54, 'V1.2', 1, 6, 6, 199, 1),
(7, 55, 'V1.2', 1, 7, 7, 212, 1),
(8, 56, 'V1.2', 1, 8, 8, 225, 0),
(9, 57, 'V1.2', 1, 9, 9, 238, 1),
(10, 58, 'V1.2', 1, 10, 10, 251, 1),
(11, 59, 'V1.2', 1, 11, 11, 264, 1),
(12, 60, 'V1.2', 1, 12, 12, 277, 0);

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "main", "logical_relations": [{"column": "item_k", "target_table": "sx_it_core", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_cm_bartr` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `item_k` BIGINT NOT NULL COMMENT '兑换道具键',
  `need_n` INT NOT NULL COMMENT '兑换所需代币',
  `lim_n` INT NOT NULL COMMENT '兑换限额',
  `union_lv` INT NOT NULL COMMENT '星盟等级门槛',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：星盟商会兑换门槛';
INSERT INTO `sx_cm_bartr` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `item_k`, `need_n`, `lim_n`, `union_lv`) VALUES
(1, 49, 'V1.2', 1, 1, 82, 238, 1),
(2, 50, 'V1.2', 1, 6, 95, 251, 2),
(3, 51, 'V1.2', 1, 11, 108, 264, 3),
(4, 52, 'V1.2', 1, 16, 121, 277, 4),
(5, 53, 'V1.2', 1, 21, 134, 290, 1),
(6, 54, 'V1.2', 1, 26, 147, 303, 2),
(7, 55, 'V1.2', 1, 31, 160, 316, 3),
(8, 56, 'V1.2', 1, 36, 173, 329, 4),
(9, 57, 'V1.2', 1, 41, 186, 342, 1),
(10, 58, 'V1.2', 1, 46, 199, 355, 2),
(11, 59, 'V1.2', 1, 3, 212, 368, 3),
(12, 60, 'V1.2', 1, 8, 225, 381, 4);

-- @table {"simulated": true, "domain": "A", "category": "商业化/礼包与商城", "seed_kind": "main", "logical_relations": [{"column": "offer_k", "target_table": "sx_cm_offer", "target_column": "cfg_k", "optional_zero": false}, {"column": "mail_k", "target_table": "sx_sc_mail", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_cm_refund` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `offer_k` BIGINT NOT NULL COMMENT '礼包键',
  `wait_s` INT NOT NULL COMMENT '补发等待秒',
  `retry_n` INT NOT NULL COMMENT '最大补发尝试数',
  `mail_k` BIGINT NOT NULL COMMENT '通知模板键',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：未投递订单的补发规则';
INSERT INTO `sx_cm_refund` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `offer_k`, `wait_s`, `retry_n`, `mail_k`) VALUES
(1, 49, 'V1.2', 1, 1, 600, 134, 1),
(2, 50, 'V1.2', 1, 2, 690, 147, 2),
(3, 51, 'V1.2', 1, 3, 780, 160, 3),
(4, 52, 'V1.2', 1, 4, 870, 173, 4),
(5, 53, 'V1.2', 1, 5, 960, 186, 5),
(6, 54, 'V1.2', 1, 6, 1050, 199, 6),
(7, 55, 'V1.2', 1, 7, 1140, 212, 7),
(8, 56, 'V1.2', 1, 8, 1230, 225, 8),
(9, 57, 'V1.2', 1, 9, 1320, 238, 9),
(10, 58, 'V1.2', 1, 10, 1410, 251, 10),
(11, 59, 'V1.2', 1, 11, 1500, 264, 11),
(12, 60, 'V1.2', 1, 12, 1590, 277, 12);
