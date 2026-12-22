"""组合24篇原创策划文档；只写demo_starfield/knowledge。"""
from __future__ import annotations

import json
import logging

import yaml

from doc_carriers import case_text
from doc_sections import enum_section, field_table, relation_table, unit_section
from docs_context import KNOWLEDGE, load_context
import profiles_a
import profiles_b
import profiles_c

LOGGER=logging.getLogger(__name__)
PROFILES={**profiles_a.PROFILES,**profiles_b.PROFILES,**profiles_c.PROFILES}


def diagrams_section(doc: dict, images: list) -> str:
    lines=[]
    for record in [r for r in images if r["doc_id"]==doc["id"]]:
        number=f"{int(doc['id'][-2:])}.{record['number']}"
        transcript="；".join(record["text"].splitlines())
        lines += [f"![图{number} {doc['title']} {record['type_name']}](../images/{record['file']})\n"
                  f"> **【图{number} 说明】** 区块/步骤编号与条件完整复述：{transcript}。"
                  "本图是模拟研发对接说明，结构与字段依据当前清单，执行节点属于对接设计；"
                  "数值示例和历史口径不替代MySQL现行参数。"]
    return "\n\n".join(lines)


def related_section(doc: dict, index: dict) -> str:
    lines=[]
    for related in doc["related"]:
        if isinstance(related,dict):
            lines.append(f"- {related['doc_id']}：pending_wave，后续批次待建，不提供失效链接。")
        else:
            target=index[related]
            lines.append(f"- [{related} {target['title']}](../{target['domain'].lower()}/{related}.md)：结合当前对象核对相关机制。")
    return "\n".join(lines)


def body(doc: dict, context: object, images: list, index: dict) -> str:
    goal,entry,flow,reject,limits,accept=PROFILES[doc["id"]]
    version=context.canon["versions"][doc["version"]]
    sections=[f"# {doc['title']}","## 一、文档范围与权威口径",context.canon["authority"]["policy"],
              f"本文为{doc['version']}机制基线的模拟策划档案；主类型为{doc['type']}，功能范围是{doc['focus']}。"
              "跨版本对照是档案回放说明，不宣称早期版本已经存在后续全部功能。当前结构来自V1.2清单，"
              "历史数值仅在明确留档的段落出现，示例数值仅在明确示例的段落出现。",
              "### 机制所属版本", "该版本主线："+"、".join(version)+"。",
              "## 二、目标与业务边界",goal,"### 入口与信息准备",entry,
              "#### 前置条件检查", "先定位目标对象，再验证入口可见、规则完整和当前玩家是否可操作。"
              "对象存在不等于满足权限，入口显示不等于窗口已开。客户端预检用于解释阻断原因，最终执行条件由服务端按当前配置确认。",
              "##### 客户端与服务端责任", "客户端负责对象选择、说明展示、重复点击抑制与恢复入口；服务端负责条件、资源、互斥及结果核对。"
              "配置库只保存模拟配置与示例记录，不承担新增订单、队列或结算账本；本轮不实现这些运行态接口。",
              "## 三、主流程与状态变化",flow,"### 状态与迁移约定",enum_section(context),
              "### 接口节点与证据", "对接节点使用Request、ReadConfig、Validate、Commit、Result、Compensate、Refresh描述职责。"
              "请求中的业务对象参数必须来自实际主键；没有声明的追踪标识与快照协议列为待定，不把图示节点名误当作现有SQL字段。"
              "服务端拒绝时保留对象与原因，恢复时查询原结果，不把超时直接等同于未执行。",
              "## 四、消耗、奖励与计算口径",unit_section(context,doc["tables"]),
              "### 单次与累计的区分",limits,
              "## 五、异常分支与边界",reject,
              "### 空结果、缺失与不支持", "查询为空可能表示对象不在范围、配置缺失或入口未开放，不能自动解释为免费、无限制或无需前置。"
              "未知枚举应拒绝推断，缺失引用应阻断受影响操作；界面恢复必须重新确认对象，不能用相邻行或同域首条数据填补空缺。",
              "## 六、关联配置表与字段", "以下长表按真实清单解释每个字段，包含客户端呈现责任与服务端校验边界。"
              "单表主键与逻辑引用来自TABLE_MANIFEST，不能把字段注释扩展为尚未定义的具体参数。",
              "### 字段对接长表",field_table(context,doc["tables"]),
              "### 逻辑关联卡片",relation_table(context,doc["tables"]),
              "## 七、研发配图与可检索图注",diagrams_section(doc,images),
              "## 八、权威真值核对载体"]
    sections += [case_text(context,key) for key in doc["carriers"]] or [
        "本篇没有新增独立数值载体；相关示例、历史或等价单位核对通过关联文档展开。不得为填充正文自行编造价格、概率、冷却或数量上限。"]
    sections += ["## 九、验收与可恢复性",accept,"### 客户端与服务端联合验收",
                 "| 检查维度 | 输入与操作 | 期望证据 | 不允许的行为 |",
                 "|---|---|---|---|",
                 f"| 对象定位 | 从{doc['tables'][0]}按完整主键进入 | 名称、条件与结果绑定同一对象 | 以相近名称替代主键 |",
                 "| 运行时取数 | 重进页面后重读配置 | 字段、版本及查询作用域可解释 | 用文档示例覆盖当前参数 |",
                 "| 条件拦截 | 构造未满足前置或互斥占用 | 明确拒绝且未产生错误消耗 | 先扣资源再报告入口关闭 |",
                 "| 成功回执 | 完成一次业务确认 | 界面、结果与奖励或状态一致 | 仅凭客户端动画确认成功 |",
                 "| 超时恢复 | 模拟确认回包丢失后重新进入 | 查询原结果并继续恢复 | 自动再次购买或重复结算 |",
                 "| 单位与对象 | 切换单位或选择另一对象 | 同对象同量纲才比较 | 张冠李戴或等价单位误报 |",
                 "## 十、版本记录与兼容说明",
                 f"本文机制归属{doc['version']}，当前数值权威为MySQL starfield_cfg。版本记录用于解释机制主线与已留档演进，"
                 "不是对全部历史表结构或所有参数的快照声明。客户端兼容策略应先检查可表现能力，再决定显示或阻断入口。",
                 "### 关联文档",related_section(doc,index),
                 "## 十一、明确待定项与交付边界",
                 "本篇末尾的待定项需要产品与研发共同确认，未确认前不可从现有字段名推导默认答案。"
                 "配置热更新时对进行中操作采用提交快照还是实时规则、运行态幂等标识由何处保存、跨端结果如何排序，"
                 "均不在配置库静态结构中自动成立。模拟图不替代实际接口契约，真实联调还需独立环境验证。"]
    return "\n\n".join(sections)+"\n"


def main() -> None:
    context=load_context()
    images=json.loads((KNOWLEDGE / "IMAGE_MANIFEST.json").read_text(encoding="utf-8"))["images"]
    index={d["id"]:d for d in context.documents}
    for doc in context.documents:
        front={"doc_id":doc["id"],"title":doc["title"],"game":context.canon["game"],"domain":doc["domain"],
               "version":doc["version"],"doc_type":doc["type"],"feature":doc["focus"],"simulated":True,
               "data_authority":"mysql_starfield_cfg","related_docs":doc["related"],"related_tables":doc["tables"]}
        folder=KNOWLEDGE / doc["domain"].lower()
        folder.mkdir(parents=True,exist_ok=True)
        text="---\n"+yaml.safe_dump(front,allow_unicode=True,sort_keys=False)+"---\n\n"+body(doc,context,images,index)
        (folder / (doc["id"]+".md")).write_text(text,encoding="utf-8",newline="\n")
    LOGGER.info("已生成%d篇模拟策划文档，所有数值载体均读取CANON",len(context.documents))


if __name__=="__main__":
    logging.basicConfig(level=logging.INFO,format="%(message)s")
    main()
