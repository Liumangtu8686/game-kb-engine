# Start doc-rag-workbench services: local_rerank (8795) -> db_mcp (8791) -> retrieval_mcp (8790) -> llm_app (8800)
$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

$VenvDir = Join-Path $RootDir ".venv"
$VenvScripts = Join-Path $VenvDir "Scripts"
$PythonExe = Join-Path $VenvScripts "python.exe"
if (-not (Test-Path $PythonExe)) {
    if ($env:ALLOW_SYSTEM_PYTHON -eq "true") {
        Write-Warning "Repository .venv not found; ALLOW_SYSTEM_PYTHON=true so falling back to PATH python."
        $PythonExe = "python"
    } else {
        throw "Repository virtualenv not found at $PythonExe. Run 'python -m venv .venv' and '.\.venv\Scripts\pip.exe install -r requirements.txt' first (or set ALLOW_SYSTEM_PYTHON=true to override)."
    }
} else {
    $env:VIRTUAL_ENV = $VenvDir
    if ($env:PATH -notlike "$VenvScripts*") {
        $env:PATH = "$VenvScripts;$env:PATH"
    }
}
Write-Host "[doc-rag-workbench] Using Python: $PythonExe"

# Load .env via python-dotenv rules (quotes/comments consistent with Python CLI; process env wins).
$EnvFile = Join-Path $RootDir ".env"
if (Test-Path $EnvFile) {
    $DotenvJson = @'
import json, os, sys
from pathlib import Path
from dotenv import dotenv_values

env_path = Path(sys.argv[1])
parsed = dotenv_values(env_path, encoding="utf-8")
out = {k: ("" if v is None else str(v)) for k, v in parsed.items() if k}
print(json.dumps(out, ensure_ascii=False))
'@ | & $PythonExe - $EnvFile
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to parse .env via python-dotenv (check that requirements.txt is installed in $PythonExe)."
    }
    $ParsedEnv = $DotenvJson | ConvertFrom-Json
    foreach ($prop in $ParsedEnv.PSObject.Properties) {
        $k = $prop.Name
        $v = [string]$prop.Value
        if ($null -eq [Environment]::GetEnvironmentVariable($k, "Process")) {
            [Environment]::SetEnvironmentVariable($k, $v, "Process")
        }
    }
}

# Preflight: resolve selected Pack, ensure var/<project_id>/ runtime dirs, and fail fast on unreachable PG.
$PackInfoJson = @'
import json, os, sys
from engine.pack_loader import load_required_project_context

pack_arg = os.environ.get("PROJECT_PACK", "")
try:
    ctx = load_required_project_context(pack_arg)
except Exception as exc:
    sys.stderr.write(f"[preflight] Invalid PROJECT_PACK ({pack_arg!r}): {exc}\n")
    sys.exit(2)

# Ensure runtime directories exist on fresh clone / empty var/.
rp = ctx.runtime_paths
for d in (rp.root, rp.draft_dir, rp.releases_dir, rp.feedback_dir, rp.data_store):
    d.mkdir(parents=True, exist_ok=True)

storage_backend = os.environ.get("STORAGE_BACKEND", "local").strip().lower()
if storage_backend == "local" and not os.environ.get("PARENTS_PATH"):
    parents_path = rp.parents_path
    parents_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with parents_path.open("x", encoding="utf-8") as handle:
            handle.write("{}\n")
    except FileExistsError:
        pass
elif storage_backend == "postgres":
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if not dsn:
        sys.stderr.write("[preflight] STORAGE_BACKEND=postgres requires DATABASE_URL in .env or process env.\n")
        sys.exit(3)
    try:
        import psycopg
        timeout_sec = max(1, int(os.environ.get("PG_CONNECT_TIMEOUT_SEC", "5") or "5"))
        with psycopg.connect(dsn, connect_timeout=timeout_sec) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                required_tables = {
                    "documents",
                    "parent_chunks",
                    "child_chunks",
                    "retrieval_configs",
                    "kb_state",
                    "ingestion_drafts",
                    "chunk_annotations",
                    "sandbox_build_jobs",
                }
                cur.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = ANY(%s)",
                    (sorted(required_tables),),
                )
                found = {row[0] for row in cur.fetchall()}
                missing = sorted(required_tables - found)
                if missing:
                    sys.stderr.write(
                        f"[preflight] PostgreSQL is reachable but missing tables {missing}. "
                        "Run sql/001~005 migrations first.\n"
                    )
                    sys.exit(4)
    except SystemExit:
        raise
    except Exception as exc:
        from urllib.parse import urlsplit
        p = urlsplit(dsn)
        target = f"{p.hostname or '?'}:{p.port or 5432}{p.path or ''}"
        sys.stderr.write(
            f"[preflight] PostgreSQL unreachable at {target} (STORAGE_BACKEND=postgres): {type(exc).__name__}\n"
            "Start PostgreSQL (e.g. docker compose up -d) or set STORAGE_BACKEND=local.\n"
        )
        sys.exit(3)

doc_dir = ctx.resolve_doc_source_dir()
doc_dir.mkdir(parents=True, exist_ok=True)
print(json.dumps({
    "project_id": ctx.project_id,
    "db_enabled": ctx.db_enabled,
    "doc_source_dir": str(doc_dir),
    "storage_backend": storage_backend,
}))
'@ | & $PythonExe -
if ($LASTEXITCODE -ne 0) {
    throw "Preflight check failed (exit code $LASTEXITCODE); services were not started."
}
$PackInfo = $PackInfoJson | ConvertFrom-Json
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

# Align derived downstream URLs when ports are customized unless explicitly overridden.
if (-not $env:RETRIEVAL_MCP_URL) {
    $env:RETRIEVAL_MCP_URL = "http://${McpHost}:${McpPort}"
}
if (-not $env:DB_MCP_URL) {
    $env:DB_MCP_URL = "http://${DbMcpHost}:${DbMcpPort}/mcp"
}
if (-not $env:LOCAL_RERANK_URL) {
    $env:LOCAL_RERANK_URL = "http://${RerankHost}:${RerankPort}/v1/rerank"
}

function Get-ListeningOwner([int]$Port) {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $conn) { return $null }
    $proc = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
    $pname = if ($proc) { $proc.ProcessName } else { "unknown" }
    return [PSCustomObject]@{ Pid = $conn.OwningProcess; Name = $pname; Port = $Port }
}

function Assert-PortFree([int]$Port, [string]$ServiceLabel) {
    $owner = Get-ListeningOwner -Port $Port
    if ($null -ne $owner) {
        throw "Port $Port ($ServiceLabel) is already in use by PID $($owner.Pid) ($($owner.Name)). Stop the existing process before starting."
    }
}

Assert-PortFree -Port ([int]$McpPort) -ServiceLabel "retrieval_mcp"
Assert-PortFree -Port ([int]$LlmPort) -ServiceLabel "llm_app"
if ($PackInfo.db_enabled) {
    Assert-PortFree -Port ([int]$DbMcpPort) -ServiceLabel "db_mcp"
}

$safeRetrievalUrl = (($env:RETRIEVAL_MCP_URL -replace '://[^/@]+@', '://***@') -replace '\?.*$', '')
Write-Host "[doc-rag-workbench] Pack=$($PackInfo.project_id) db_enabled=$($PackInfo.db_enabled) storage=$($PackInfo.storage_backend) retrieval=$safeRetrievalUrl"

# Bypass Windows system proxy for local loopback health check
[System.Net.WebRequest]::DefaultWebProxy = New-Object System.Net.WebProxy

$rerankProc = $null
$dbMcpProc = $null
$mcpProc = $null
$workerProc = $null
$llmExitCode = 0

try {
    $rerankOwner = Get-ListeningOwner -Port ([int]$RerankPort)
    if ($null -ne $rerankOwner) {
        Write-Warning "[doc-rag-workbench] [1/5] Port $RerankPort already in use by PID $($rerankOwner.Pid) ($($rerankOwner.Name)); skipping local_rerank spawn."
    } else {
        Write-Host "[doc-rag-workbench] [1/5] Starting local_rerank on http://${RerankHost}:${RerankPort} ..."
        $rerankProc = Start-Process -FilePath $PythonExe `
            -ArgumentList "-m", "uvicorn", "local_rerank_server:app", "--host", $RerankHost, "--port", $RerankPort `
            -WorkingDirectory $RootDir `
            -NoNewWindow `
            -PassThru
        $null = $rerankProc.Handle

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
                if ($PackInfo.project_id -and $resp.project_id -and $resp.project_id -ne $PackInfo.project_id) {
                    throw "retrieval_mcp project_id mismatch: expected=$($PackInfo.project_id) actual=$($resp.project_id)"
                }
                $ready = $true
                break
            }
        } catch {
            if ($_.Exception.Message -like "*project_id mismatch*") { throw }
            Start-Sleep -Milliseconds 500
        }
    }

    if (-not $ready) {
        throw "Timed out waiting for retrieval_mcp health check at $healthUrl"
    }

    if ($PackInfo.storage_backend -eq "postgres" -and $env:START_INGESTION_WORKER -ne "false") {
        # Default auto-launched worker to draft-only mode unless INGESTION_WATCH_ENABLED is explicitly configured,
        # preventing accidental cross-Pack deletion if a user switches Pack before switching DATABASE_URL.
        if ([string]::IsNullOrWhiteSpace($env:INGESTION_WATCH_ENABLED)) {
            $env:INGESTION_WATCH_ENABLED = "false"
        }
        Write-Host "[doc-rag-workbench] [3.5/5] Starting ingestion worker (PG draft consumer, watch=$($env:INGESTION_WATCH_ENABLED)) ..."
        $workerProc = Start-Process -FilePath $PythonExe `
            -ArgumentList "-m", "engine.ingestion.worker" `
            -WorkingDirectory $RootDir `
            -NoNewWindow `
            -PassThru
        $null = $workerProc.Handle
    }

    Write-Host "[doc-rag-workbench] [4/5] retrieval_mcp ready. Starting llm_app on http://${LlmHost}:${LlmPort} ..."
    & $PythonExe -m uvicorn apps.workbench.main:app --host $LlmHost --port $LlmPort
    $llmExitCode = if ($null -ne $LASTEXITCODE) { [int]$LASTEXITCODE } else { 0 }
} finally {
    if ($workerProc -ne $null -and -not $workerProc.HasExited) {
        Write-Host "[doc-rag-workbench] Stopping ingestion worker (PID $($workerProc.Id)) ..."
        Stop-Process -Id $workerProc.Id -Force -ErrorAction SilentlyContinue
    }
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

exit $llmExitCode
