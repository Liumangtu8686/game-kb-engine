# Project Pack 接入模板

复制本目录到 `packs/<your_project_id>/` 后，按需填写：

1. `manifest.yaml`：设置唯一 `project_id`、版本号与 `db_enabled`。
2. `project.yaml`：配置游戏名称、币种、单位换算、`doc_source_dir` 与可选 `table_manifest_path`。
3. `routing.yaml`：配置表名/主键识别规则与数值/路由触发词。
4. `evidence_policy.yaml`：配置权威口径、单位缩放与拒答短语。
5. `retrieval.yaml`：配置 Embedding/Rerank 模型、维度与检索阈值。
6. `glossary.yaml`：配置项目专有术语词典（注入独立 BM25 分词器）。

> 严禁在 Pack 内写入任何 API Key、数据库密码或带口令的 `DATABASE_URL`；所有密钥仅由部署环境变量注入。
