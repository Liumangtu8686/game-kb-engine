# Start doc-rag-workbench services: local_rerank (8795) -> db_mcp (8791) -> retrieval_mcp (8790) -> llm_app (8800)
$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

$PythonExe = Join-Path $RootDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

$EnvFile = Join-Path $RootDir ".env"
if (Test-Path $EnvFile) {
    Get-Content $EnvFile -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#")) { return }
        $idx = $line.IndexOf("=")
        if ($idx -gt 0) {
            $k = $line.Substring(0, $idx).Trim()
            $v = $line.Substring($idx + 1).Trim()
            if ($null -eq [Environment]::GetEnvironmentVariable($k, "Process")) {
                [Environment]::SetEnvironmentVariable($k, $v, "Process")
            }
        }
    }
}

# Resolve the selected Pack before starting any child processes.
$PackInfo = @'
import json
import os
from engine.pack_loader import load_required_project_context

ctx = load_required_project_context(os.environ.get("PROJECT_PACK", ""))
if os.environ.get("STORAGE_BACKEND", "local").lower() == "local" and not os.environ.get("PARENTS_PATH"):
    parents_path = ctx.runtime_paths.parents_path
    parents_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with parents_path.open("x", encoding="utf-8") as handle:
            handle.write("{}\n")
    except FileExistsError:
        pass
print(json.dumps({"db_enabled": ctx.db_enabled, "doc_source_dir": str(ctx.resolve_doc_source_dir())}))
'@ | & $PythonExe -
if ($LASTEXITCODE -ne 0) {
    throw "Invalid PROJECT_PACK; services were not started."
}
$PackInfo = $PackInfo | ConvertFrom-Json
if (-not $env:DOC_ASSETS_DIRS) {
    $env:DOC_ASSETS_DIRS = $PackInfo.doc_source_dir
}

$McpHost = if ($env:RETRIEVAL_MCP_HOST) { $env:RETRIEVAL_MCP_HOST } else { "127.0.0.1" }
$McpPort = if ($env:RETRIEVAL_MCP_PORT) { $env:RETRIEVAL_MCP_PORT } else { "8790" }
$DbMcpHost = if ($env:DB_MCP_HOST) { $env:DB_MCP_HOST } else { "127.0.0.1" }
$DbMcpPort = if ($env:DB_MCP_PORT) { $env:DB_MCP_PORT } else { "8791" }
$LlmHost = if ($env:LLM_APP_HOST) { $env:LLM_APP_HOST } else { "127.0.0.1" }
$LlmPort = if ($env:LLM_APP_PORT) { $env:LLM_APP_PORT } else { "8800" }
$RerankHost = if ($env:RERANK_SERVER_HOST) { $env:RERANK_SERVER_HOST } else { "127.0.0.1" }
$RerankPort = if ($env:RERANK_SERVER_PORT) { $env:RERANK_SERVER_PORT } else { "8795" }

# Bypass Windows system proxy for local loopback health check
[System.Net.WebRequest]::DefaultWebProxy = New-Object System.Net.WebProxy

$rerankProc = $null
$dbMcpProc = $null
$mcpProc = $null

try {
    Write-Host "[doc-rag-workbench] [1/5] Starting local_rerank on http://${RerankHost}:${RerankPort} ..."
    $rerankProc = Start-Process -FilePath $PythonExe `
        -ArgumentList "-m", "uvicorn", "local_rerank_server:app", "--host", $RerankHost, "--port", $RerankPort `
        -WorkingDirectory $RootDir `
        -NoNewWindow `
        -PassThru

    $rerankReady = $false
    for ($i = 0; $i -lt 120; $i++) {
        if ($rerankProc.HasExited) {
            Write-Warning "local_rerank exited prematurely with code $($rerankProc.ExitCode); continuing in degraded rerank mode."
            $rerankProc = $null
            break
        }
        try {
            $rerankResp = Invoke-RestMethod -Uri "http://${RerankHost}:${RerankPort}/health" -Method Get -TimeoutSec 2
            if ($rerankResp.status -eq "ok") {
                $rerankReady = $true
                break
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }

    if (-not $rerankReady -and $rerankProc -ne $null) {
        Write-Warning "Timed out waiting for local_rerank health check; stopping local_rerank and continuing in degraded mode."
        Stop-Process -Id $rerankProc.Id -Force -ErrorAction SilentlyContinue
        $rerankProc = $null
    }

    if ($PackInfo.db_enabled) {
        Write-Host "[doc-rag-workbench] [2/5] Starting db_mcp on http://${DbMcpHost}:${DbMcpPort} ..."
        $dbMcpProc = Start-Process -FilePath $PythonExe `
            -ArgumentList "-m", "engine.db_mcp.server", "--transport", "http", "--host", $DbMcpHost, "--port", $DbMcpPort `
            -WorkingDirectory $RootDir `
            -NoNewWindow `
            -PassThru

        $dbReady = $false
        for ($i = 0; $i -lt 60; $i++) {
            if ($dbMcpProc.HasExited) {
                Write-Warning "db_mcp exited prematurely with code $($dbMcpProc.ExitCode); continuing without db_mcp (doc-only degraded mode)."
                $dbMcpProc = $null
                break
            }
            try {
                $dbResp = Invoke-RestMethod -Uri "http://${DbMcpHost}:${DbMcpPort}/health" -Method Get -TimeoutSec 2
                if ($dbResp.status -eq "ok" -or $dbResp.status -eq "degraded") {
                    if ($dbResp.status -eq "degraded") {
                        Write-Warning "db_mcp started in degraded mode (MySQL unreachable: $($dbResp.detail))."
                    }
                    $dbReady = $true
                    break
                }
            } catch {
                Start-Sleep -Milliseconds 500
            }
        }

        if (-not $dbReady -and $dbMcpProc -ne $null) {
            Write-Warning "Timed out waiting for db_mcp health check; stopping db_mcp and continuing in doc-only degraded mode."
            Stop-Process -Id $dbMcpProc.Id -Force -ErrorAction SilentlyContinue
            $dbMcpProc = $null
        }
    } else {
        Write-Host "[doc-rag-workbench] [2/5] Skipping db_mcp (db_enabled=false)."
    }

    Write-Host "[doc-rag-workbench] [3/5] Starting retrieval_mcp on http://${McpHost}:${McpPort} ..."
    $mcpProc = Start-Process -FilePath $PythonExe `
        -ArgumentList "-m", "engine.retrieval.retrieval_mcp.server", "--transport", "http", "--host", $McpHost, "--port", $McpPort `
        -WorkingDirectory $RootDir `
        -NoNewWindow `
        -PassThru

    $healthUrl = "http://${McpHost}:${McpPort}/health"
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        if ($mcpProc.HasExited) {
            throw "retrieval_mcp exited prematurely with code $($mcpProc.ExitCode)"
        }
        try {
            $resp = Invoke-RestMethod -Uri $healthUrl -Method Get -TimeoutSec 2
            if ($resp.status -eq "ok") {
                $ready = $true
                break
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }

    if (-not $ready) {
        throw "Timed out waiting for retrieval_mcp health check at $healthUrl"
    }

    Write-Host "[doc-rag-workbench] [4/5] retrieval_mcp ready. Starting llm_app on http://${LlmHost}:${LlmPort} ..."
    & $PythonExe -m uvicorn apps.workbench.main:app --host $LlmHost --port $LlmPort
} finally {
    if ($rerankProc -ne $null -and -not $rerankProc.HasExited) {
        Write-Host "[doc-rag-workbench] [5/5] Stopping local_rerank (PID $($rerankProc.Id)) ..."
        Stop-Process -Id $rerankProc.Id -Force -ErrorAction SilentlyContinue
    }
    if ($mcpProc -ne $null -and -not $mcpProc.HasExited) {
        Write-Host "[doc-rag-workbench] Stopping retrieval_mcp (PID $($mcpProc.Id)) ..."
        Stop-Process -Id $mcpProc.Id -Force -ErrorAction SilentlyContinue
    }
    if ($dbMcpProc -ne $null -and -not $dbMcpProc.HasExited) {
        Write-Host "[doc-rag-workbench] Stopping db_mcp (PID $($dbMcpProc.Id)) ..."
        Stop-Process -Id $dbMcpProc.Id -Force -ErrorAction SilentlyContinue
    }
}
