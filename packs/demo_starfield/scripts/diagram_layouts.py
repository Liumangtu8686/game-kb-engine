"""四类布局；业务标签全部来自真值/表清单，接口节点为待实现对接设计。"""
from __future__ import annotations


def field_lines(context: object, table: str, limit: int = 5) -> str:
    columns = context.tables[table]["columns"]
    usable = [c for c in columns if c["name"] not in {"simulated","rev_tag","cfg_k"}]
    return "\n".join(f"{c['name']}：{c['comment']}" for c in usable[:limit])


def ui(canvas: object, spec: dict, context: object) -> None:
    primary = spec["tables"][0]
    secondary = spec["tables"][1]
    text_key = next(c["name"] for c in context.tables[primary]["columns"] if c["name"]=="name_tid")
    boolean = context.canon["enums"]["boolean"]
    bodies = [f"功能：{spec['focus']}\n名称：{primary}.{text_key}\n关联文本库获取中文名称\n不可把文本键作为可见文案\n图标资源：清单未定义，接口待定",
              f"详情读取：{primary}\n"+field_lines(context,primary,5),
              f"交互补充：{secondary}\n"+field_lines(context,secondary,5),
              f"按钮：{boolean[1]} / {boolean[0]}\n红点：可操作且有未确认变化\n禁止重复提交；等待服务端确认\n失败保留对象键并刷新状态"]
    titles = ["1 / 名称与对象识别","2 / 规则与配置明细","3 / 消耗、条件与提示","4 / 按钮状态与红点"]
    for i,(title,body) in enumerate(zip(titles,bodies)):
        canvas.panel((85+(i%2)*1290,290+(i//2)*620,1140,540),title,body)
    canvas.draw.rounded_rectangle((1405,1310,1815,1390),radius=12,fill=canvas.style["colors"]["navy"])
    canvas.draw.rounded_rectangle((1870,1310,2390,1390),radius=12,fill=canvas.style["colors"]["background"])
    canvas.text("确认｜"+boolean[1],(1440,1330,340,55),"small","white")
    canvas.text("不可操作｜"+boolean[0],(1905,1330,450,55),"small","muted")
    canvas.text("图例：边框为交互区；标识是配置映射，红点策略为客户端设计约定。",(90,1550,2400,70),"small","muted")


def state(canvas: object, spec: dict, context: object) -> None:
    states = context.canon["enums"]["state_e"]
    numbers = list(states)
    labels = [f"1 / {numbers[0]} {states[numbers[0]]}",f"2 / {numbers[1]} {states[numbers[1]]}",
              f"3 / {numbers[2]} {states[numbers[2]]}","4 / 互斥与异常拦截"]
    bodies = [f"入口：{spec['focus']}\n按对象键读取配置与前置条件\n等待服务端校验；按钮防连点\n本地预览不代表已提交成功",
              "对象、版本与资源均通过校验\n服务端确认运行态结果\n客户端据确认刷新状态\n配置库只读，不承担订单写入",
              "窗口结束或对象不再可用\n保留结果用于回放与说明\n禁止按旧快照重复执行\n重新进入时获取新配置",
              f"目标表：{spec['tables'][0]}\n条件不满足：停留待处理\n互斥占用：不扣除资源\n超时：查询结果后恢复或补偿"]
    for i in range(4):
        canvas.panel((85+(i%2)*1290,300+(i//2)*620,1140,500),labels[i],bodies[i])
    canvas.arrow((1230,550),(1360,550))
    canvas.arrow((650,805),(650,915))
    canvas.draw.line([(1940,915),(1940,850),(1300,850),(1300,250),(650,250)],
                     fill=canvas.style["colors"]["warning"],width=5)
    canvas.arrow((650,250),(650,295),"warning")
    canvas.text("迁移：校验成功 → 已生效；窗口关闭 → 已封存；异常阻断 → 待处理。",(90,1500,2400,70),"small")
    canvas.text("图例：复用CANON状态枚举作为协议规划；不宣称每张配置表都有状态列。",(90,1570,2400,60),"small","muted")


def sequence(canvas: object, spec: dict, context: object) -> None:
    names = ["客户端","业务服务（规划）","MySQL配置只读","结果/补偿（规划）"]
    xs = [350,980,1610,2240]
    for x,name in zip(xs,names):
        canvas.panel((x-270,250,540,100),name,"")
        canvas.draw.line((x,355,x,1530),fill=canvas.style["colors"]["border"],width=3)
    table = context.tables[spec["tables"][0]]
    keys = ", ".join(table["pk_columns"])
    steps = [(0,1,f"1 / Request：{keys}；目标：{spec['focus']}"),
             (1,2,f"2 / ReadConfig：{table['table_name']}；版本取当前配置"),
             (2,1,"3 / ConfigSnapshot：返回已校验字段与文本映射"),
             (1,1,"4 / Validate：身份、对象、条件、互斥与资源；任一失败即拦截"),
             (1,3,"5 / 成功分支 Commit：运行态生效；仅有奖励包时执行发奖"),
             (3,1,"6 / Result：成功确认或明确失败；超时不能推断未提交"),
             (1,3,"7 / 失败分支 Compensate：核对原结果后补发或回滚；幂等标识待定"),
             (1,0,"8 / Refresh：返回结果并重读配额/队列/窗口；失败说明可恢复条件")]
    for i,(start,end,text) in enumerate(steps):
        y=390+i*140
        canvas.draw.rectangle((90,y-5,2500,y+55),fill=canvas.style["colors"]["background"])
        canvas.text(text,(95,y,2380,65),"small")
        if start==end:
            canvas.arrow((xs[start],y+80),(xs[start]+210,y+80),"warning")
        else:
            canvas.arrow((xs[start],y+80),(xs[end],y+80),"warning" if i==6 else "accent")
    canvas.text("图例：DB只读；Commit/Compensate是对接设计，不在配置库中创建事务表。",(95,1590,2380,60),"small","muted")


def relation(canvas: object, spec: dict, context: object) -> None:
    for i,name in enumerate(spec["tables"][:4]):
        table = context.tables[name]
        pk = ", ".join(table["pk_columns"])
        canvas.panel((85,280+i*305,1430,275),f"{i+1} / {name}",
                     f"{table['table_comment']}\n主键：{pk}\n"+field_lines(context,name,1))
        relations = table["logical_relations"]
        if relations:
            rel = next((r for r in relations if r["column"]!="name_tid"),relations[0])
            text = f"{rel['column']}\n→ {rel['target_table']}\n.{rel['target_column']}"
            canvas.arrow((1520,390+i*305),(1650,390+i*305))
        else:
            text = "本表未声明可确定的逻辑关联\n不得凭同名字段创建外键"
        canvas.text(text,(1690,320+i*305,810,180),"small")
    canvas.text("图例：箭头表示MANIFEST声明的逻辑关联；无显式外键，不能默认一对一。",(90,1550,2400,70),"small","muted")


def relation_version(canvas: object, spec: dict, context: object) -> None:
    versions = context.canon["versions"]
    for i,(version,features) in enumerate(versions.items()):
        canvas.panel((90+i*850,300,760,650),f"{i+1} / {version}","\n".join(features))
        if i<2:
            canvas.arrow((855+i*850,620),(930+i*850,620))
    candidates = [e for e in context.canon["evolution"] if e["table"] in spec["tables"]]
    if candidates:
        entry=candidates[0]
        values=" → ".join(f"{v}：{n}" for v,n in entry["values"].items())
        text=f"4 / {entry['table']}.{entry['column']}\n{values}\n量纲：{context.canon['units'][entry['unit']]['symbol']}；历史留档与当前配置分开解释。"
    else:
        text="4 / 版本对照按CANON主线，不虚构历史价格或配置快照。\n关联："+"、".join(spec["tables"][:3])+"\n当前数值仍需读取MySQL starfield_cfg。"
    canvas.panel((90,1080,2420,420),"演进口径与关联范围",text)
