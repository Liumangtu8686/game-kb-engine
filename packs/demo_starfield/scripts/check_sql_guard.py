"""可选：只在内存调用既有只读守卫，不加载.env、不连接任何数据库。"""
from __future__ import annotations

import json
import logging
from pathlib import Path
import sys

# 用户明确要求复用现有守卫，保持原文件只读。
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from engine.db_mcp.exceptions import SQLGuardViolationError, BlockedSchemaError, DatabaseNotAllowedError
from engine.db_mcp.sql_guard import SQLReadOnlyGuard

LOGGER = logging.getLogger(__name__)
ALLOWED = [
    "SELECT cfg_k,fen_n FROM starfield_cfg.sx_cm_offer WHERE on_b=1",
    "SELECT cfg_k,SUM(qty_n) FROM starfield_cfg.sx_rw_line GROUP BY cfg_k",
    "SELECT o.cfg_k,t.body_s FROM starfield_cfg.sx_cm_offer o JOIN starfield_cfg.sx_txt_locale t ON o.name_tid=t.cfg_k",
    "SHOW TABLES FROM starfield_cfg",
]
BLOCKED = [
    "DELETE FROM starfield_cfg.sx_cm_offer",
    "UPDATE starfield_cfg.sx_cm_offer SET fen_n=1",
    "DROP TABLE starfield_cfg.sx_cm_offer",
    "SELECT * FROM mysql.user",
    "SELECT * FROM outside_demo.sx_unrelated",
    "SELECT * FROM starfield_cfg.sx_cm_offer FOR UPDATE",
    "SELECT 1; DELETE FROM starfield_cfg.sx_cm_offer",
]


def check() -> dict:
    guard = SQLReadOnlyGuard(allowed_databases=("starfield_cfg",))
    for sql in ALLOWED:
        guard.validate_and_rewrite(sql)
    for sql in BLOCKED:
        try:
            guard.validate_and_rewrite(sql)
        except (SQLGuardViolationError, BlockedSchemaError, DatabaseNotAllowedError):
            continue
        raise ValueError("预期拦截语句被放行")
    return {"simulated":True, "allowed":len(ALLOWED), "blocked":len(BLOCKED),
            "database_connections":0, "status":"passed"}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    LOGGER.info(json.dumps(check(), ensure_ascii=False))
