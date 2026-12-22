"""配置字段、公式与接口说明的组合章节；避免手工重复参数。"""
from __future__ import annotations


def guidance(column: dict) -> tuple[str,str]:
    name = column["name"]
    if name == "name_tid" or name == "body_tid":
        return "关联文本库后展示中文，未就绪时显示加载提示", "按文本键读取，不把名称作为业务主键"
    if name in {"cfg_k","step_n"}:
        return "保留对象与等级定位，不在翻页时丢失", "按完整主键定位；复合键缺项时拒绝模糊执行"
    if name == "rev_tag":
        return "说明结构来自现行清单，不伪造旧版字段快照", "只读现行配置；历史口径另外引用真值留档"
    if name == "simulated":
        return "保留模拟数据身份，不显示为真实玩家实测结果", "模拟标记不能作为功能开放或权限依据"
    if name.endswith("_k"):
        return "展示关联对象的名称与来源，避免跨对象复用缓存", "按清单声明校验引用；没有声明时不凭同名连接"
    if name.endswith("_bp"):
        return "按单位字典换算展示比例，不能直接追加百分号", "保存万分比原值；概率与相对权重分别处理"
    if name.endswith("_pm"):
        return "明确显示千分比系数及作用环节", "换算到统一量纲后计算，不将系数当作固定数量"
    if name.endswith("_ms"):
        return "动画或等待提示使用毫秒，并与业务时长区分", "按毫秒单位解释，不把客户端表现时钟作为结算依据"
    if name.endswith("_ts"):
        return "展示绝对窗口，注明来自服务端配置", "以Unix秒解释；不得与开服相对日数直接比较"
    if name.endswith("_s") and column["type"].startswith(("INT","BIGINT")):
        return "以秒级时长说明周期与剩余预测", "持续时间不等于绝对时间戳，结算由业务服务确认"
    if name.endswith("_b"):
        return "区分入口隐藏、按钮不可点和数据尚未就绪", "开关只是一项条件，还需校验窗口、权限与对象"
    if name.endswith("_e"):
        return "按真值枚举字典显示语义，未知值不猜测", "只接受统一字典的合法枚举，不把类型枚举当布尔"
    if "CHAR" in column["type"] or column["type"]=="TEXT":
        return "按约定解析后展示，不直接执行字符串内容", "序列化串必须校验格式及引用，拒绝未定义协议"
    return "显示字段自身业务含义，并保留查询对象范围", "按注释解释数量或阈值，不能因同名字段而跨实体套值"


def field_table(context: object, names: list[str]) -> str:
    parts=[]
    for table_name in names:
        table=context.tables[table_name]
        parts += [f"#### 配置实体：{table_name}",
                  f"{table['table_comment']}。主键为 "+"、".join(f"`{k}`" for k in table["pk_columns"])+
                  "；字段说明来自当前解析清单，不宣称这些列在全部历史版本均已存在。",
                  "| 字段 | 类型 | 配置含义 | 客户端对接 | 服务端约束 |",
                  "|---|---|---|---|---|"]
        for column in table["columns"]:
            client,server=guidance(column)
            parts.append(f"| `{column['name']}` | {column['type']} | {column['comment']} | {client} | {server} |")
    return "\n\n".join(p if not p.startswith("|") else p for p in parts).replace("|\n\n|","|\n|")


def relation_table(context: object, names: list[str]) -> str:
    lines=["| 来源表/字段 | 目标表/字段 | 编码与查询注意事项 |","|---|---|---|"]
    for name in names:
        for relation in context.tables[name]["logical_relations"]:
            target=f"{relation['target_table']}.{relation['target_column']}"
            hint="序列化奖励串先解析道具项，不能按整串直接连接" if relation.get("encoding") else "逻辑关联，不是显式外键；先约束对象再连接"
            if relation.get("optional_zero"):
                hint+="；链首或链尾允许空引用约定"
            lines.append(f"| `{name}.{relation['column']}` | `{target}` | {hint} |")
    return "\n".join(lines)


def unit_section(context: object, names: list[str]) -> str:
    parts=["数量计算先固定对象，再统一量纲；显示格式不应改变存储单位。金额、时长、比例是不同维度，不能直接相加。下面是单位字典定义的精确换算，不是任何玩法当前数值。",
           "| 单位 | 规范量纲 | 换算因子 | 对接要求 |","|---|---|---|---|"]
    for name,spec in context.canon["units"].items():
        parts.append(f"| {spec['symbol']} | {spec['canonical']} | {spec['factor']} | 原值乘因子后才比较，同对象同维度才能判差异 |")
    parts.append("公式约定：规范值 = 原始值 × 单位字典因子。当前收益或消耗的计算还必须满足前置条件；" 
                 "涉及多个对象时分别计算后再汇总。分段累加需要先限定对象与等级范围，连接奖励明细后不得重复累计商品或购买次数。")
    parts.append("消耗与奖励说明：只在相关实体明确声明消耗字段、奖励包或道具引用时解释其作用；" 
                 "未配置奖励的浏览、切换和预览不自动发奖，未定义收费的动作不能凭界面按钮推断需要扣费。" 
                 "运行态消耗提交、奖励投递与结果补偿是业务服务对接设计，配置库本身保持只读。")
    return "\n\n".join(parts).replace("|\n\n|","|\n|")


def enum_section(context: object) -> str:
    parts=["| 规划状态枚举 | 语义 | 迁移条件与界面处理 |","|---|---|---|"]
    conditions=["等待身份、对象及资源校验，拒绝时保留可恢复说明", "服务端确认执行结果后刷新界面，不以点击事件代替确认", "窗口结束或对象不可用；历史结果保留，禁止重复执行"]
    for (value,label),condition in zip(context.canon["enums"]["state_e"].items(),conditions):
        parts.append(f"| {value} | {label} | {condition} |")
    parts.append("此处复用统一状态字典描述客户端与服务端的协议规划，不宣称相关配置表都存在状态字段。" 
                 "是否新增运行态状态列、由哪个存储承载，以及迁移结果如何持久化，均在后续研发对接中确认。")
    return "\n".join(parts)
