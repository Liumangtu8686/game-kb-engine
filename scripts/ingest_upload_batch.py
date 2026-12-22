"""一键批量入库：docx 上传 -> worker 清洗/QA/Agent 复核 -> 审核 -> 落盘 + pgvector 入库。

绕坑说明：`python -m ingestion.worker` 的 run_forever 会周期性被 data/ 目录巡检（对老文档做 CPU
embedding，单篇 20~50s）阻塞，导致新草稿队列迟迟不被处理。本脚本不走守护循环，而是按阶段直接调用
`IngestionWorker.poll_drafts_once()`（只处理草稿队列，不触发目录巡检），把队列推进与耗时入库解耦。

前置条件（需已运行）：
    - PostgreSQL / MySQL（见 .env）
    - retrieval_mcp (8790)、db_mcp (8791)
    - llm_app (8800)：上传与审核走其 HTTP API

用法：
    python scripts/ingest_upload_batch.py --source-dir ./docs_to_ingest
    python scripts/ingest_upload_batch.py --resume            # 续跑已有草稿
    python scripts/ingest_upload_batch.py --status            # 仅查看草稿状态
    python scripts/ingest_upload_batch.py --source-dir ... --dry-run
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import httpx

BASE_URL = "http://127.0.0.1:8800"
POLL_INTERVAL_SEC = 3.0
HEALTH_TIMEOUT_SEC = 5.0
UPLOAD_TIMEOUT_SEC = 60.0
REQUEST_TIMEOUT_SEC = 20.0
APPROVE_TIMEOUT_SEC = 30.0
FINALIZE_TIMEOUT_SEC = 3600.0
STATE_PATH = Path(__file__).parent / "ingest_upload_state.json"

TERMINAL_STATUSES = {"indexed", "rejected"}
ACTIONABLE_STATUSES = {"pending_review", "agent_reviewed", "script_cleaned"}
APPROVE_PAYLOAD_BASE: dict[str, Any] = {
    "markdown_content": None,
    "image_patches": [],
    "doc_metadata": {},
    "annotations": [],
    "doc_status": "active",
}


# ---------------------------------------------------------------- state ---

def load_state() -> dict[str, Any]:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"drafts": {}}


def save_state(state: dict[str, Any]) -> None:
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


# ------------------------------------------------------------- HTTP API ---

def check_llm_app(client: httpx.Client, base_url: str) -> None:
    try:
        resp = client.get(f"{base_url}/health", timeout=HEALTH_TIMEOUT_SEC)
        resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001 - 入口预检，转成可读提示
        raise SystemExit(
            f"llm_app 未就绪（{base_url}/health 不可达：{exc}）。请先启动 uvicorn llm_app.main:app。"
        ) from exc


def upload(client: httpx.Client, base_url: str, path: Path) -> str:
    with path.open("rb") as fh:
        resp = client.post(
            f"{base_url}/api/ingestion/drafts/upload",
            files={
                "file": (
                    path.name,
                    fh,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            timeout=UPLOAD_TIMEOUT_SEC,
        )
    resp.raise_for_status()
    return resp.json()["draft"]["draft_id"]


def get_detail(client: httpx.Client, base_url: str, draft_id: str) -> dict[str, Any]:
    resp = client.get(f"{base_url}/api/ingestion/drafts/{draft_id}", timeout=REQUEST_TIMEOUT_SEC)
    resp.raise_for_status()
    return resp.json()


def approve(client: httpx.Client, base_url: str, draft_id: str, detail: dict[str, Any]) -> None:
    payload = dict(APPROVE_PAYLOAD_BASE)
    payload["image_patches"] = detail.get("image_patches", [])
    payload["doc_metadata"] = detail.get("doc_metadata", {})
    resp = client.post(
        f"{base_url}/api/ingestion/drafts/{draft_id}/approve",
        json=payload,
        timeout=APPROVE_TIMEOUT_SEC,
    )
    resp.raise_for_status()


# ----------------------------------------------------- worker (in-proc) ---

class DraftQueueRunner:
    """进程内草稿队列推进器：只调 poll_drafts_once，不跑 data/ 目录巡检。"""

    def __init__(self) -> None:
        from engine.ingestion.config import IngestionSettings, load_project_dotenv
        from engine.ingestion.worker import build_worker

        load_project_dotenv()
        self._worker, self._store, _writer = build_worker(IngestionSettings())

    def poll_once(self) -> dict[str, int]:
        return self._worker.poll_drafts_once()

    def close(self) -> None:
        self._store.close()


# ---------------------------------------------------------------- flows ---

def submit_files(
    client: httpx.Client, base_url: str, source_dir: Path, state: dict[str, Any], dry_run: bool
) -> None:
    drafts: dict[str, Any] = state["drafts"]
    files = sorted(source_dir.rglob("*.docx"))
    print(f"found {len(files)} docx under {source_dir}", flush=True)
    for path in files:
        key = str(path)
        if key in drafts and drafts[key].get("draft_id"):
            print(f"skip already submitted: {path.name}", flush=True)
            continue
        if dry_run:
            print(f"[dry-run] would upload {path}", flush=True)
            continue
        draft_id = upload(client, base_url, path)
        drafts[key] = {
            "draft_id": draft_id,
            "name": path.name,
            "submitted_at_iso": datetime.now(timezone.utc).isoformat(),
        }
        save_state(state)
        print(f"uploaded {path.name} -> {draft_id}", flush=True)


def process_uploaded_phase(
    runner: DraftQueueRunner, client: httpx.Client, base_url: str, state: dict[str, Any]
) -> int:
    """阶段一：uploaded 草稿 -> 清洗/QA/Agent 复核 -> pending_review，并自动审核放行。"""
    counts = runner.poll_once()
    print(f"[phase1] poll_drafts_once -> {counts}", flush=True)

    approved = 0
    for meta in state["drafts"].values():
        draft_id = meta["draft_id"]
        detail = get_detail(client, base_url, draft_id)
        status = detail.get("status")
        if status in ACTIONABLE_STATUSES:
            approve(client, base_url, draft_id, detail)
            approved += 1
            print(f"  [{meta.get('name')}] approved from status={status}", flush=True)
        elif status in TERMINAL_STATUSES:
            print(f"  [{meta.get('name')}] already terminal: {status}", flush=True)
    return approved


def process_approved_phase(
    runner: DraftQueueRunner, client: httpx.Client, base_url: str, state: dict[str, Any]
) -> None:
    """阶段二：approved 草稿 -> 落盘 + pgvector 入库 -> indexed（embedding 耗时，逐轮推进）。"""
    pending = list(state["drafts"].values())
    deadline = time.monotonic() + FINALIZE_TIMEOUT_SEC
    while time.monotonic() < deadline:
        todo = [
            m for m in pending
            if get_detail(client, base_url, m["draft_id"]).get("status") not in TERMINAL_STATUSES
        ]
        if not todo:
            break
        counts = runner.poll_once()
        print(
            f"[phase2] poll_drafts_once -> {counts} (remaining={len(todo)}, "
            f"elapsed={int(FINALIZE_TIMEOUT_SEC - (deadline - time.monotonic()))}s)",
            flush=True,
        )
        if counts.get("approved", 0) == 0 and counts.get("uploaded", 0) == 0:
            time.sleep(POLL_INTERVAL_SEC)
    else:
        print("WARNING: phase2 timed out, some drafts may still be pending", flush=True)


# -------------------------------------------------------------- report ---

def print_status_table(client: httpx.Client, base_url: str, state: dict[str, Any]) -> int:
    rows: list[tuple[str, str, dict[str, Any]]] = []
    for meta in state["drafts"].values():
        detail = get_detail(client, base_url, meta["draft_id"])
        rows.append((meta.get("name", ""), meta["draft_id"], detail))
        status = detail.get("status")
        err = (detail.get("error_message") or "")[:160]
        preview = detail.get("chunk_preview_summary") or {}
        line = f"{meta.get('name')} -> {meta['draft_id']}: {status}"
        if preview:
            line += f" (parents={preview.get('parent_count')}, children={preview.get('child_count')})"
        if err:
            line += f" ERROR={err}"
        print(line, flush=True)
    ok = sum(1 for _, _, d in rows if d.get("status") == "indexed")
    bad = len(rows) - ok
    print(f"\nSUMMARY: indexed={ok} not_indexed={bad} total={len(rows)}", flush=True)
    return 0 if bad == 0 and rows else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="一键批量 docx 入库（含 worker 绕坑）")
    parser.add_argument("--source-dir", type=Path, default=None, help="待上传 .docx 所在目录")
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--resume", action="store_true", help="跳过上传，直接续跑已有草稿")
    parser.add_argument("--status", action="store_true", help="仅输出当前草稿状态表")
    parser.add_argument("--dry-run", action="store_true", help="仅列出待上传文件")
    args = parser.parse_args()

    state = load_state()
    client = httpx.Client()
    check_llm_app(client, args.base_url)

    if args.status:
        return print_status_table(client, args.base_url, state)

    if not args.resume:
        if args.source_dir is None:
            raise SystemExit("未指定 --source-dir（若仅续跑已有草稿，请加 --resume）。")
        submit_files(client, args.base_url, args.source_dir, state, args.dry_run)
    if args.dry_run or not state["drafts"]:
        return 0

    runner = DraftQueueRunner()
    try:
        process_uploaded_phase(runner, client, args.base_url, state)
        process_approved_phase(runner, client, args.base_url, state)
    finally:
        runner.close()
    return print_status_table(client, args.base_url, state)


if __name__ == "__main__":
    raise SystemExit(main())
