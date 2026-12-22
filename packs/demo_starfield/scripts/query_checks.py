"""在内存SQLite执行等价查询验证数据可查询性；不是MySQL集成测试。"""
from __future__ import annotations

import sqlite3

from sql_pack_parser import ParsedPack
from verify_rules import require

QUERIES = {
    "localized_offer_join": "SELECT o.cfg_k,t.body_s,o.fen_n FROM sx_cm_offer o JOIN sx_txt_locale t ON o.name_tid=t.cfg_k WHERE o.on_b=1",
    "reward_multihop_join": "SELECT o.cfg_k,l.item_k,i.stack_n,t.body_s FROM sx_cm_offer o JOIN sx_rw_line l ON o.bundle_k=l.cfg_k JOIN sx_it_core i ON l.item_k=i.cfg_k JOIN sx_txt_locale t ON i.name_tid=t.cfg_k",
    "reward_group_by": "SELECT cfg_k,SUM(qty_n) FROM sx_rw_line GROUP BY cfg_k HAVING COUNT(*)>=3",
    "growth_between": "SELECT cfg_k,step_n,xp_n FROM sx_hr_level WHERE step_n BETWEEN 2 AND 4",
    "unshelved_anti_join": "SELECT o.cfg_k FROM sx_cm_offer o LEFT JOIN sx_cm_shelf s ON s.offer_k=o.cfg_k WHERE s.cfg_k IS NULL",
    "disabled_switch": "SELECT cfg_k FROM sx_ex_gate WHERE on_b=0",
    "active_window": "SELECT cfg_k FROM sx_ev_season WHERE begin_ts<=1930550000 AND close_ts>1930550000 AND on_b=1",
    "union_research_join": "SELECT u.cfg_k,u.mem_n,r.fee_pm FROM sx_sc_union u JOIN sx_rs_union r ON u.cfg_k=r.cfg_k WHERE r.cap_n>0",
}


def verify_queryability(pack: ParsedPack) -> dict:
    connection = sqlite3.connect(":memory:")
    try:
        for name, table in pack.tables.items():
            columns = [c["name"] for c in table["columns"]]
            definitions = [f'"{c["name"]}" ' + ("TEXT" if "CHAR" in c["type"] or c["type"]=="TEXT" else "INTEGER")
                           for c in table["columns"]]
            connection.execute(f'CREATE TABLE "{name}" (' + ",".join(definitions) + ")")
            statement = f'INSERT INTO "{name}" VALUES (' + ",".join("?" for _ in columns) + ")"
            connection.executemany(statement, [tuple(row[k] for k in columns) for row in pack.rows[name]])
        outcomes = {name:len(connection.execute(sql).fetchall()) for name,sql in QUERIES.items()}
        require(all(n>0 for n in outcomes.values()), "必须使关联、聚合、范围、反关联、开关查询均非空")
        return outcomes
    finally:
        connection.close()
