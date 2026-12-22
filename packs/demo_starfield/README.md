# 《星域远征》模拟配置与策划资料包

simulated: true — 模拟数据。Wave 0包含100张原创配置表、构建真值及验证工具；Wave 1A新增域A–C的24篇策划文档与30张程序化PNG研发图。不含千表压测。

当前具体数值、限购、冷却、价格与开关以 MySQL `starfield_cfg` 为唯一真理。
`CANON_TRUTH.yaml` 是构建时口径源，示例/历史值不写入当前配置表；当前库种子全部为 V1.2。
V1.0/V1.1只在真值文件保存历史演进。此包不读取原资料、旧库或项目根目录 `.env`。

## 本地静态验证

在项目根目录执行（依赖见本目录 requirements.txt；不安装也不启动任何服务）：

```powershell
.venv/Scripts/python.exe -B packs/demo_starfield/scripts/build_mysql_pack.py
.venv/Scripts/python.exe -B packs/demo_starfield/scripts/verify_mysql_pack.py
.venv/Scripts/python.exe -B -m unittest discover -s packs/demo_starfield/tests -v
.venv/Scripts/python.exe -B packs/demo_starfield/scripts/check_sql_guard.py
```

构建器只写本目录 mysql/init/ 下19份域配置SQL与建库SQL，保留只读账号模板。
校验器独立解析SQL AST并生成 TABLE_MANIFEST.json 和 VERIFICATION_REPORT.json；清单每表一行以满足800行限制。
清单中的逻辑关联来自SQL内机器标签，列结构、注释、主键和种子行数来自实际SQL解析；无显式外键。
序列化奖励串的逻辑关联带 encoding=reward_v1，其余关联为标量键，optional_zero表示链首/链尾。

种子包括12行主配置、48行等级/奖励明细、48行道具与96行文本。对象名、等级、窗口、状态、资源和奖励都采用固定的原创生成规则，结果可复现。
所有奖励串的道具引用及标量逻辑关联均验证存在，另以内存SQLite运行八类非空查询。
SQLite检查只验证关系查询和样例语义；MySQL AST解析及只读守卫检查不等于真实MySQL导入成功。

## 敏感词扫描

默认不内置任何原项目词。未传入词表时报告明确标为 not_configured，不能将此状态当作敏感词扫描已经通过。
支持每行一个词的外部UTF-8文件、重复CLI参数或进程环境变量：

```powershell
.venv/Scripts/python.exe -B packs/demo_starfield/scripts/verify_mysql_pack.py --sensitive-file $env:STARFIELD_SENSITIVE_WORDS_FILE
# 也可设置 STARFIELD_SENSITIVE_WORDS_FILE，或 STARFIELD_SENSITIVE_WORDS_JSON 的JSON字符串数组。
# --sensitive-word 可重复使用；真实敏感词建议放私有文件，避免进入命令历史。
```

扫描覆盖本包所有文本，包括脚本、SQL、清单和说明；失败时不打印命中词或片段。
尚未提供私有词表，工具无法据此证明与外部未知素材绝无偶合；本包设计不读取或复制原公司资料。

## 可选：独立测试MySQL导入与只读账号

本轮没有加载任何MySQL。以后可使用另建的本地空测试实例，例如映射到3319；不要指向现有3307。
连接值从 `.env.example` 所列进程环境变量取得，密码在运行时注入；示例文件不是自动加载器。

1. 确认目标实例独立且 `starfield_cfg` 为空。按文件名顺序加载 `mysql/init/00_database.sql` 及01–19域SQL。
   每份域SQL自行切换到 `starfield_cfg`。这些是一次性初始化脚本，不含 DROP/清空操作，重复加载会因重名表而失败。
2. 使用管理客户端从进程环境获取主机、端口、账号和口令；不要把口令拼到命令行。
   若用 Python/PyMySQL，使用 `os.environ[...]` 传给 connect 的对应参数，逐语句执行已解析的SQL；不要开启不受控多语句模式。
3. `99_readonly_user.sql` 是模板，`${...}` 不会由MySQL自动展开。只对独立实例创建新账号，使用安全参数绑定传入用户、来源主机、口令。
   唯一授权为 `SELECT, SHOW VIEW ON starfield_cfg.*`；没有写权限或全局权限。只读账号必须是新建账号，避免沿用已有额外授权。
4. 用只读账号验证实际授权，再执行 scripts/query_checks.py 中的 SELECT（通过导入 QUERIES 获取）；8类查询应全部返回非空。
   可将 SHOW TABLES 的表数与清单比对，并按清单逐表核对字段数量及种子行数。
5. 运行上面的 `check_sql_guard.py`：它只调用既有 `engine/db_mcp/sql_guard.py` 的纯内存校验，
   应放行4条、拦截7条，包含写操作、系统库、越界库、加锁读和多语句；该脚本不连接数据库，也不会加载根目录 `.env`。

## 文件定位

- CANON_TRUTH.yaml：11域、单位、枚举、三版本演进、8差异及4防误报用例。
- mysql/init/00_database.sql：建库；01–19*.sql：按业务域/职责拆分的100表结构和种子。
- mysql/init/99_readonly_user.sql：环境变量占位的最小授权模板。
- mysql/TABLE_MANIFEST.json：SQL解析生成的100表机器清单。
- mysql/VERIFICATION_REPORT.json：最近一次静态实际检查结果。
- scripts/catalog*.py、pack_model.py、seed_values.py：原创职责、字段、关联与确定性数据规则。
- scripts/build_mysql_pack.py：离线构建；sql_pack_parser.py、verify_rules.py、verify_mysql_pack.py：独立解析/验证。
- scripts/query_checks.py、check_sql_guard.py：内存关系查询与既有只读守卫验证。
- tests/test_pack.py：数据漂移、错误对象、悬空引用、重复负载、配额等负向回归。

修改全局数值后先改真值并重新构建，再运行完整验证；只改SQL会被用例/演进核验发现。

## Wave 1A 文档与PNG引擎

完整清单、兼容性结论与逐篇统计见 [Wave 1A交付报告](reports/WAVE1A_DELIVERY.md)。
配图与正文全部从CANON_TRUTH.yaml和TABLE_MANIFEST.json读取表列及业务参数；图标资源映射未定义处明确待定，不伪造字段。
CANON中“本轮不生成文档/图片”的scope是Wave 0阶段边界；本批按Wave 1A任务扩展产物，未改动真值数值。
系统Python已提供Pillow；使用requirements-docs.txt声明的环境执行：

```powershell
python -B packs/demo_starfield/scripts/render_diagrams.py
python -B packs/demo_starfield/scripts/build_docs_pack.py
python -B packs/demo_starfield/scripts/verify_docs_pack.py
python -B packs/demo_starfield/scripts/write_wave1a_report.py
```

后续文档批次可用verify_docs_pack.py --spec指定全量预算规格；所有技术报告位于reports/，不混入knowledge/策划文档计数。
