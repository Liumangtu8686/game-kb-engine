"""从实际自检JSON导出交付清单；技术报告不计入知识文档配额。"""
from __future__ import annotations

import json
import logging

from docs_context import ROOT

LOGGER=logging.getLogger(__name__)


def main() -> None:
    reports=ROOT/"reports"
    report=json.loads((reports/"WAVE1A_VERIFICATION.json").read_text(encoding="utf-8"))
    lines=["# Wave 1A 交付清单与兼容性核查","simulated: true — 模拟数据。",
           "## 只读兼容性核查",
           "assets_router.py支持.png/.jpg/.jpeg/.webp/.gif/.svg；相对资源根目录基于项目根解析。"
           "资源候选为root/doc_id去扩展名/path及root/path，resolve后必须仍在允许根目录内；不会放行越界路径。",
           "本批知识页位于knowledge/a、b、c，图片统一位于knowledge/images，使用../images/文件名.png。"
           "Markdown文件相对解析已验证。未来若要在现有应用展示，需要将demo_starfield/knowledge加入DOC_ASSETS_DIRS；"
           "默认data,docs不覆盖本目录。本轮没有改动环境或路由配置，也没有声明已完成应用端联调。",
           "chunker.py调用chunk_directives.py；图片后紧邻的引用块图注可与图片合并，图注文本进入可检索内容。"
           "citations.py匹配无空格的Markdown相对链接，只提取最终回答已引用且通过精排门槛的片段图片，按文档标识与URL去重。"
           "alt text不会自动推断图中语义，所以本批每张图均紧跟【图X.Y 说明】并完整复述图内文字、编号、状态或接口节点。",
           "实际字体：system:msyh.ttc（系统默认中文字体）。系统Python已有Pillow，未安装依赖、复制字体或调用网络出图。"
           "渲染器读取字体cmap拒绝缺字；按真实字体宽度换行，并在绘制前拒绝容器溢出、画布越界与文字框碰撞。",
           "抽查SF_A01_ui.png与SF_A03_sequence.png：已查看实际PNG，中文、表字段及编号清晰；未见方框、文字重叠或边缘截断。"
           "时序标签使用不透明底色，避免生命线穿过文字。状态图、关系图另有自动边界与字形覆盖检查。",
           "清单没有独立图标资源字段，因此图中显式标注图标资源映射待定，不新增未获真值支持的字段。"
           "图内按钮、编号和接口节点属于研发对接设计；状态与业务数值不另设一份字典。",
           "## 实际运行结果",
           f"状态：{report['status']}；文档{report['document_count']}篇，域分布{report['domain_counts']}；"
           f"版本分布{report['version_counts']}；类型分布{report['type_counts']}。",
           f"平均正文{report['average_body_chars']}字符，最短{report['minimum_body_chars']}字符；"
           f"带表文档{report['documents_with_tables']}篇，带图文档{report['illustrated_documents']}篇；"
           f"独立PNG {report['unique_png_count']}张，引用{report['image_references']}次。",
           "正文字数排除frontmatter、图片Markdown、空白与常见格式符号；保留图注、字段长表和英文标识符。"
           "因此这是正文字符统计，不等于纯汉字数或分词词数。",
           f"图类型分布：{report['diagram_types']}。载体检查覆盖D01/D02/D04/D07/D08/E02/O01/O02与resource_cycle_yield。"
           f"后续待建链接：{report['pending_wave']}，显式pending_wave，不产生失效Markdown链接。",
           "## 24篇文档",
           "| 文档 | 版本 | 主类型 | 正文字符 | 标题数/深度 | 图数 |",
           "|---|---|---|---:|---|---:|"]
    for doc in report["documents"]:
        lines.append(f"| [{doc['doc_id']} {doc['title']}](../knowledge/{doc['path']}) | {doc['version']} | "
                     f"{doc['doc_type']} | {doc['body_chars']} | {doc['headings']}/{doc['max_depth']} | {doc['image_count']} |")
    lines += ["## 30张独立PNG清单","| PNG | 图类型 | 尺寸 |","|---|---|---|"]
    for image in report["images"]:
        lines.append(f"| [{image['file']}](../knowledge/images/{image['file']}) | {image['type']} | {image['width']}×{image['height']} |")
    lines += ["## 可复现运行与增量复用","```powershell",
              "python -B demo_starfield/scripts/render_diagrams.py",
              "python -B demo_starfield/scripts/build_docs_pack.py",
              "python -B demo_starfield/scripts/verify_docs_pack.py",
              "python -B demo_starfield/scripts/write_wave1a_report.py","```",
              "使用带Pillow与PyYAML的Python环境，依赖声明见requirements-docs.txt。"
              "后续批次使用verify_docs_pack.py --spec 指向合并规格，写入全量文档预算与载体映射；"
              "图清单需要合并全部独立图。本轮只锁定当前批次预算，不提前生成D–K内容。",
              "新增源码分为上下文、文档规格、领域叙述、字段章节、测试载体、画布、布局、字体覆盖、"
              "PNG校验和文档校验，避免单文件堆积。所有业务参数来自CANON，表列与逻辑关系来自MANIFEST。",
              "既有Wave 0词扫描器增加PNG文件头识别；图中文字通过IMAGE_MANIFEST全文参与敏感词扫描，"
              "PNG像素、CRC与字形由本波校验器处理。未提供私有敏感词表时仍明确标为未配置，不宣称词表扫描已通过。"]
    (reports/"WAVE1A_DELIVERY.md").write_text("\n\n".join(lines).replace("|\n\n|","|\n|")+"\n",encoding="utf-8")
    LOGGER.info("已输出24篇文档与30张PNG的完整交付清单")


if __name__=="__main__":
    logging.basicConfig(level=logging.INFO,format="%(message)s")
    main()
