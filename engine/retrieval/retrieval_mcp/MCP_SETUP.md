# `doc-mcp`（`doc-rag-workbench` / `retrieval_mcp`）外部客户端接入指南

`retrieval_mcp` 是 `doc-rag-workbench` 的只读知识库检索底座，将混合检索（`bge-m3 + BM25 + RRF + Rerank`）、目录浏览与黄金错题本封装为只读 MCP 服务，暴露以下 5 个只读工具：

- `doc.search_game_docs(query, top_k=5)`
- `doc.search_golden_qa(query, top_k=2, min_score=0.85)`
- `doc.list_game_docs(keyword="")`
- `doc.get_doc_outline(doc_id)`
- `doc.read_doc_section(doc_id, heading_path="", full_doc=False)`

---

## 1. 启动服务

### 方式 A：Streamable HTTP 模式（推荐用于共享后台 / 多宿主连接）
默认监听 `http://127.0.0.1:8790`，MCP 端点为 `/mcp`，健康检查为 `GET /health`：

```powershell
.\.venv\Scripts\python.exe -m retrieval_mcp.server --transport http --host 127.0.0.1 --port 8790
```

### 方式 B：stdio 模式（本地 IDE / CLI 自动拉起子进程）
> 注意：stdio 模式下日志全部输出至 `stderr`，确保 `stdout` 纯净承载 JSON-RPC。

```powershell
.\.venv\Scripts\python.exe -m retrieval_mcp.server --transport stdio
```

---

## 2. Codex CLI 配置示例 (`~/.codex/config.toml`)

### Streamable HTTP（需先启动 HTTP 服务）
```toml
[mcp_servers.doc_mcp]
url = "http://127.0.0.1:8790/mcp"
```

### stdio（由 Codex CLI 自动拉起）
```toml
[mcp_servers.doc_mcp]
command = "<PROJECT_ROOT>\\.venv\\Scripts\\python.exe"
args = ["-m", "retrieval_mcp.server", "--transport", "stdio"]
cwd = "<PROJECT_ROOT>"
```

---

## 3. Gemini CLI / Antigravity 配置示例 (`settings.json` / `mcp_config.json`)

### Streamable HTTP
```json
{
  "mcpServers": {
    "doc-mcp": {
      "httpUrl": "http://127.0.0.1:8790/mcp"
    }
  }
}
```

### stdio
```json
{
  "mcpServers": {
    "doc-mcp": {
      "command": "<PROJECT_ROOT>\\.venv\\Scripts\\python.exe",
      "args": ["-m", "retrieval_mcp.server", "--transport", "stdio"],
      "cwd": "<PROJECT_ROOT>"
    }
  }
}
```

---

## 4. Cursor 配置示例 (`.cursor/mcp.json`)

### Streamable HTTP
```json
{
  "mcpServers": {
    "doc-mcp": {
      "url": "http://127.0.0.1:8790/mcp"
    }
  }
}
```

### stdio
```json
{
  "mcpServers": {
    "doc-mcp": {
      "command": "<PROJECT_ROOT>\\.venv\\Scripts\\python.exe",
      "args": ["-m", "retrieval_mcp.server", "--transport", "stdio"],
      "cwd": "<PROJECT_ROOT>"
    }
  }
}
```
