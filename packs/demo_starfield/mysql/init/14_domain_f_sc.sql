-- simulated: true；邮件与社交通知
USE `starfield_cfg`;

-- @table {"simulated": true, "domain": "F", "category": "邮件与社交通知", "seed_kind": "main", "logical_relations": [{"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sc_union` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `mem_n` INT NOT NULL COMMENT '星盟成员数量上限',
  `need_n` INT NOT NULL COMMENT '建盟资源消耗',
  `join_lv` INT NOT NULL COMMENT '入盟星港等级',
  `cd_s` INT NOT NULL COMMENT '退盟冷却秒',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：星盟基础等级与成员容量';
INSERT INTO `sx_sc_union` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `mem_n`, `need_n`, `join_lv`, `cd_s`) VALUES
(1, 61, 'V1.2', 1, 61, 121, 3, 600),
(2, 62, 'V1.2', 1, 251, 134, 4, 690),
(3, 63, 'V1.2', 1, 264, 147, 5, 780),
(4, 64, 'V1.2', 1, 277, 160, 6, 870),
(5, 65, 'V1.2', 1, 290, 173, 7, 960),
(6, 66, 'V1.2', 1, 303, 186, 8, 1050),
(7, 67, 'V1.2', 1, 316, 199, 9, 1140),
(8, 68, 'V1.2', 1, 329, 212, 10, 1230),
(9, 69, 'V1.2', 1, 342, 225, 11, 1320),
(10, 70, 'V1.2', 1, 355, 238, 12, 1410),
(11, 71, 'V1.2', 1, 368, 251, 13, 1500),
(12, 72, 'V1.2', 1, 381, 264, 14, 1590);

-- @table {"simulated": true, "domain": "F", "category": "邮件与社交通知", "seed_kind": "main", "logical_relations": [{"column": "union_k", "target_table": "sx_sc_union", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sc_rank` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `union_k` BIGINT NOT NULL COMMENT '星盟规则键',
  `role_e` INT NOT NULL COMMENT '职位枚举',
  `cap_n` INT NOT NULL COMMENT '职位人数上限',
  `rights_s` VARCHAR(240) NOT NULL COMMENT '权限分隔串',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：星盟职位权限与人数';
INSERT INTO `sx_sc_rank` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `union_k`, `role_e`, `cap_n`, `rights_s`) VALUES
(1, 61, 'V1.2', 1, 1, 13, 2, 'invite'),
(2, 62, 'V1.2', 1, 2, 31, 3, 'invite|research'),
(3, 63, 'V1.2', 1, 3, 47, 1, 'invite|research|broadcast'),
(4, 64, 'V1.2', 1, 4, 13, 2, 'invite'),
(5, 65, 'V1.2', 1, 5, 31, 3, 'invite|research'),
(6, 66, 'V1.2', 1, 6, 47, 1, 'invite|research|broadcast'),
(7, 67, 'V1.2', 1, 7, 13, 2, 'invite'),
(8, 68, 'V1.2', 1, 8, 31, 3, 'invite|research'),
(9, 69, 'V1.2', 1, 9, 47, 1, 'invite|research|broadcast'),
(10, 70, 'V1.2', 1, 10, 13, 2, 'invite'),
(11, 71, 'V1.2', 1, 11, 31, 3, 'invite|research'),
(12, 72, 'V1.2', 1, 12, 47, 1, 'invite|research|broadcast');

-- @table {"simulated": true, "domain": "F", "category": "邮件与社交通知", "seed_kind": "main", "logical_relations": [{"column": "body_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}, {"column": "bundle_k", "target_table": "sx_rw_bundle", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sc_mail` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `body_tid` BIGINT NOT NULL COMMENT '邮件正文文本键',
  `bundle_k` BIGINT NOT NULL COMMENT '附件奖励包',
  `ttl_s` INT NOT NULL COMMENT '邮件保留秒',
  `claim_b` TINYINT NOT NULL COMMENT '允许领取附件',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：系统邮件模板与附件寿命';
INSERT INTO `sx_sc_mail` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `body_tid`, `bundle_k`, `ttl_s`, `claim_b`) VALUES
(1, 61, 'V1.2', 1, 61, 1, 1230, 1),
(2, 62, 'V1.2', 1, 62, 2, 1320, 1),
(3, 63, 'V1.2', 1, 63, 3, 1410, 1),
(4, 64, 'V1.2', 1, 64, 4, 1500, 0),
(5, 65, 'V1.2', 1, 65, 5, 1590, 1),
(6, 66, 'V1.2', 1, 66, 6, 1680, 1),
(7, 67, 'V1.2', 1, 67, 7, 1770, 1),
(8, 68, 'V1.2', 1, 68, 8, 1860, 0),
(9, 69, 'V1.2', 1, 69, 9, 1950, 1),
(10, 70, 'V1.2', 1, 70, 10, 2040, 1),
(11, 71, 'V1.2', 1, 71, 11, 2130, 1),
(12, 72, 'V1.2', 1, 72, 12, 2220, 0);

-- @table {"simulated": true, "domain": "F", "category": "邮件与社交通知", "seed_kind": "main", "logical_relations": [{"column": "mail_k", "target_table": "sx_sc_mail", "target_column": "cfg_k", "optional_zero": false}, {"column": "name_tid", "target_table": "sx_txt_locale", "target_column": "cfg_k", "optional_zero": false}]}
CREATE TABLE `sx_sc_channel` (
  `cfg_k` BIGINT NOT NULL COMMENT '原创配置或对象键',
  `name_tid` BIGINT NOT NULL COMMENT '中文名文本键，关联模拟文本库',
  `rev_tag` VARCHAR(8) NOT NULL COMMENT '当前生效版本，仅V1.2',
  `simulated` TINYINT NOT NULL COMMENT '模拟数据标识，固定为真',
  `lane_e` INT NOT NULL COMMENT '频道类别',
  `need_lv` INT NOT NULL COMMENT '发言等级',
  `cd_s` INT NOT NULL COMMENT '发言冷却秒',
  `mail_k` BIGINT NOT NULL COMMENT '通知模板键',
  `on_b` TINYINT NOT NULL COMMENT '频道开关',
  PRIMARY KEY (`cfg_k`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='模拟数据：聊天频道公告与发言门槛';
INSERT INTO `sx_sc_channel` (`cfg_k`, `name_tid`, `rev_tag`, `simulated`, `lane_e`, `need_lv`, `cd_s`, `mail_k`, `on_b`) VALUES
(1, 61, 'V1.2', 1, 3, 1, 1140, 1, 1),
(2, 62, 'V1.2', 1, 7, 2, 1230, 2, 1),
(3, 63, 'V1.2', 1, 11, 3, 1320, 3, 1),
(4, 64, 'V1.2', 1, 3, 4, 1410, 4, 0),
(5, 65, 'V1.2', 1, 7, 1, 1500, 5, 1),
(6, 66, 'V1.2', 1, 11, 2, 1590, 6, 1),
(7, 67, 'V1.2', 1, 3, 3, 1680, 7, 1),
(8, 68, 'V1.2', 1, 7, 4, 1770, 8, 0),
(9, 69, 'V1.2', 1, 11, 1, 1860, 9, 1),
(10, 70, 'V1.2', 1, 3, 2, 1950, 10, 1),
(11, 71, 'V1.2', 1, 7, 3, 2040, 11, 1),
(12, 72, 'V1.2', 1, 11, 4, 2130, 12, 0);
