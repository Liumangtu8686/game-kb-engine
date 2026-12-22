# Wave 1A 交付清单与兼容性核查

simulated: true — 模拟数据。

## 只读兼容性核查

assets_router.py支持.png/.jpg/.jpeg/.webp/.gif/.svg；相对资源根目录基于项目根解析。资源候选为root/doc_id去扩展名/path及root/path，resolve后必须仍在允许根目录内；不会放行越界路径。

本批知识页位于knowledge/a、b、c，图片统一位于knowledge/images，使用../images/文件名.png。Markdown文件相对解析已验证。未来若要在现有应用展示，需要将demo_starfield/knowledge加入DOC_ASSETS_DIRS；默认data,docs不覆盖本目录。本轮没有改动环境或路由配置，也没有声明已完成应用端联调。

chunker.py调用chunk_directives.py；图片后紧邻的引用块图注可与图片合并，图注文本进入可检索内容。citations.py匹配无空格的Markdown相对链接，只提取最终回答已引用且通过精排门槛的片段图片，按文档标识与URL去重。alt text不会自动推断图中语义，所以本批每张图均紧跟【图X.Y 说明】并完整复述图内文字、编号、状态或接口节点。

实际字体：system:msyh.ttc（系统默认中文字体）。系统Python已有Pillow，未安装依赖、复制字体或调用网络出图。渲染器读取字体cmap拒绝缺字；按真实字体宽度换行，并在绘制前拒绝容器溢出、画布越界与文字框碰撞。

抽查SF_A01_ui.png与SF_A03_sequence.png：已查看实际PNG，中文、表字段及编号清晰；未见方框、文字重叠或边缘截断。时序标签使用不透明底色，避免生命线穿过文字。状态图、关系图另有自动边界与字形覆盖检查。

清单没有独立图标资源字段，因此图中显式标注图标资源映射待定，不新增未获真值支持的字段。图内按钮、编号和接口节点属于研发对接设计；状态与业务数值不另设一份字典。

## 实际运行结果

状态：passed；文档24篇，域分布{'A': 10, 'B': 8, 'C': 6}；版本分布{'V1.0': 14, 'V1.2': 5, 'V1.1': 5}；类型分布{'玩法/交互': 7, '规则': 7, '配置说明': 6, 'FAQ': 1, '版本变更': 3}。

平均正文7033.67字符，最短6142字符；带表文档24篇，带图文档24篇；独立PNG 30张，引用30次。

正文字数排除frontmatter、图片Markdown、空白与常见格式符号；保留图注、字段长表和英文标识符。因此这是正文字符统计，不等于纯汉字数或分词词数。

图类型分布：{'UI线框': 7, '交互时序': 7, '数据表关系/版本演进': 10, '状态机': 6}。载体检查覆盖D01/D02/D04/D07/D08/E02/O01/O02与resource_cycle_yield。后续待建链接：['SF_E01']，显式pending_wave，不产生失效Markdown链接。

## 24篇文档

| 文档 | 版本 | 主类型 | 正文字符 | 标题数/深度 | 图数 |
|---|---|---|---:|---|---:|
| [SF_A01 星港补给包](../knowledge/a/SF_A01.md) | V1.0 | 玩法/交互 | 8549 | 29/5 | 2 |
| [SF_A02 商会货架](../knowledge/a/SF_A02.md) | V1.0 | 玩法/交互 | 7904 | 28/5 | 2 |
| [SF_A03 购买与发奖](../knowledge/a/SF_A03.md) | V1.0 | 规则 | 8793 | 29/5 | 2 |
| [SF_A04 周期特权](../knowledge/a/SF_A04.md) | V1.0 | 规则 | 6772 | 28/5 | 2 |
| [SF_A05 商品配置](../knowledge/a/SF_A05.md) | V1.2 | 配置说明 | 8105 | 28/5 | 2 |
| [SF_A06 定价口径](../knowledge/a/SF_A06.md) | V1.0 | 规则 | 8185 | 28/5 | 2 |
| [SF_A07 限购FAQ](../knowledge/a/SF_A07.md) | V1.2 | FAQ | 7733 | 28/5 | 1 |
| [SF_A08 失败补发](../knowledge/a/SF_A08.md) | V1.0 | 玩法/交互 | 7581 | 28/5 | 1 |
| [SF_A09 V1.1变更](../knowledge/a/SF_A09.md) | V1.1 | 版本变更 | 7588 | 28/5 | 1 |
| [SF_A10 V1.2变更](../knowledge/a/SF_A10.md) | V1.2 | 版本变更 | 7341 | 28/5 | 1 |
| [SF_B01 轨道基地](../knowledge/b/SF_B01.md) | V1.0 | 玩法/交互 | 6151 | 28/5 | 1 |
| [SF_B02 设施升级](../knowledge/b/SF_B02.md) | V1.0 | 规则 | 6321 | 28/5 | 1 |
| [SF_B03 状态表现](../knowledge/b/SF_B03.md) | V1.0 | 玩法/交互 | 6157 | 28/5 | 1 |
| [SF_B04 研究树](../knowledge/b/SF_B04.md) | V1.1 | 玩法/交互 | 6400 | 28/5 | 1 |
| [SF_B05 前置条件](../knowledge/b/SF_B05.md) | V1.0 | 规则 | 6425 | 28/5 | 1 |
| [SF_B06 队列互斥](../knowledge/b/SF_B06.md) | V1.0 | 规则 | 6237 | 28/5 | 1 |
| [SF_B07 建筑科技配置](../knowledge/b/SF_B07.md) | V1.1 | 配置说明 | 6521 | 28/5 | 1 |
| [SF_B08 版本变更](../knowledge/b/SF_B08.md) | V1.2 | 版本变更 | 6235 | 28/5 | 1 |
| [SF_C01 星图探索](../knowledge/c/SF_C01.md) | V1.0 | 玩法/交互 | 6223 | 28/5 | 1 |
| [SF_C02 矿带采集](../knowledge/c/SF_C02.md) | V1.0 | 规则 | 6367 | 28/5 | 1 |
| [SF_C03 遗迹关卡](../knowledge/c/SF_C03.md) | V1.1 | 配置说明 | 6706 | 28/5 | 1 |
| [SF_C04 资源保护](../knowledge/c/SF_C04.md) | V1.0 | 配置说明 | 6142 | 28/5 | 1 |
| [SF_C05 跨区交互](../knowledge/c/SF_C05.md) | V1.2 | 配置说明 | 6263 | 28/5 | 1 |
| [SF_C06 世界事件配置](../knowledge/c/SF_C06.md) | V1.1 | 配置说明 | 8109 | 28/5 | 1 |

## 30张独立PNG清单

| PNG | 图类型 | 尺寸 |
|---|---|---|
| [SF_A01_ui.png](../knowledge/images/SF_A01_ui.png) | UI线框 | 2600×1800 |
| [SF_A01_sequence.png](../knowledge/images/SF_A01_sequence.png) | 交互时序 | 2600×1800 |
| [SF_A02_ui.png](../knowledge/images/SF_A02_ui.png) | UI线框 | 2600×1800 |
| [SF_A02_relation.png](../knowledge/images/SF_A02_relation.png) | 数据表关系 | 2600×1800 |
| [SF_A03_sequence.png](../knowledge/images/SF_A03_sequence.png) | 交互时序 | 2600×1800 |
| [SF_A03_state.png](../knowledge/images/SF_A03_state.png) | 状态机 | 2600×1800 |
| [SF_A04_state.png](../knowledge/images/SF_A04_state.png) | 状态机 | 2600×1800 |
| [SF_A04_ui.png](../knowledge/images/SF_A04_ui.png) | UI线框 | 2600×1800 |
| [SF_A05_relation.png](../knowledge/images/SF_A05_relation.png) | 数据表关系 | 2600×1800 |
| [SF_A05_relation_version.png](../knowledge/images/SF_A05_relation_version.png) | 版本演进 | 2600×1800 |
| [SF_A06_relation.png](../knowledge/images/SF_A06_relation.png) | 数据表关系 | 2600×1800 |
| [SF_A06_sequence.png](../knowledge/images/SF_A06_sequence.png) | 交互时序 | 2600×1800 |
| [SF_A07_ui.png](../knowledge/images/SF_A07_ui.png) | UI线框 | 2600×1800 |
| [SF_A08_sequence.png](../knowledge/images/SF_A08_sequence.png) | 交互时序 | 2600×1800 |
| [SF_A09_relation_version.png](../knowledge/images/SF_A09_relation_version.png) | 版本演进 | 2600×1800 |
| [SF_A10_relation_version.png](../knowledge/images/SF_A10_relation_version.png) | 版本演进 | 2600×1800 |
| [SF_B01_ui.png](../knowledge/images/SF_B01_ui.png) | UI线框 | 2600×1800 |
| [SF_B02_state.png](../knowledge/images/SF_B02_state.png) | 状态机 | 2600×1800 |
| [SF_B03_state.png](../knowledge/images/SF_B03_state.png) | 状态机 | 2600×1800 |
| [SF_B04_ui.png](../knowledge/images/SF_B04_ui.png) | UI线框 | 2600×1800 |
| [SF_B05_relation.png](../knowledge/images/SF_B05_relation.png) | 数据表关系 | 2600×1800 |
| [SF_B06_sequence.png](../knowledge/images/SF_B06_sequence.png) | 交互时序 | 2600×1800 |
| [SF_B07_relation.png](../knowledge/images/SF_B07_relation.png) | 数据表关系 | 2600×1800 |
| [SF_B08_relation_version.png](../knowledge/images/SF_B08_relation_version.png) | 版本演进 | 2600×1800 |
| [SF_C01_ui.png](../knowledge/images/SF_C01_ui.png) | UI线框 | 2600×1800 |
| [SF_C02_state.png](../knowledge/images/SF_C02_state.png) | 状态机 | 2600×1800 |
| [SF_C03_sequence.png](../knowledge/images/SF_C03_sequence.png) | 交互时序 | 2600×1800 |
| [SF_C04_state.png](../knowledge/images/SF_C04_state.png) | 状态机 | 2600×1800 |
| [SF_C05_sequence.png](../knowledge/images/SF_C05_sequence.png) | 交互时序 | 2600×1800 |
| [SF_C06_relation.png](../knowledge/images/SF_C06_relation.png) | 数据表关系 | 2600×1800 |

## 可复现运行与增量复用

```powershell

python -B demo_starfield/scripts/render_diagrams.py

python -B demo_starfield/scripts/build_docs_pack.py

python -B demo_starfield/scripts/verify_docs_pack.py

python -B demo_starfield/scripts/write_wave1a_report.py

```

使用带Pillow与PyYAML的Python环境，依赖声明见requirements-docs.txt。后续批次使用verify_docs_pack.py --spec 指向合并规格，写入全量文档预算与载体映射；图清单需要合并全部独立图。本轮只锁定当前批次预算，不提前生成D–K内容。

新增源码分为上下文、文档规格、领域叙述、字段章节、测试载体、画布、布局、字体覆盖、PNG校验和文档校验，避免单文件堆积。所有业务参数来自CANON，表列与逻辑关系来自MANIFEST。

既有Wave 0词扫描器增加PNG文件头识别；图中文字通过IMAGE_MANIFEST全文参与敏感词扫描，PNG像素、CRC与字形由本波校验器处理。未提供私有敏感词表时仍明确标为未配置，不宣称词表扫描已通过。
