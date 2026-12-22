"""Project Pack 加载器、var/<project_id>/ 运行态路径构建与跨服务握手校验。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from pydantic import ValidationError
import yaml

from engine.pack_loader.exceptions import (
    PackNotFoundError,
    PackValidationError,
    ProjectHandshakeMismatchError,
)
from engine.pack_loader.schemas import (
    EvidencePolicy,
    GlossaryConfig,
    PackManifest,
    ProjectContext,
    ProjectProfile,
    RetrievalPackConfig,
    RoutingConfig,
    RuntimePaths,
    TableColumnSummary,
    TableManifestSummary,
    TableSummary,
)
from engine.pack_loader.validators import (
    compute_pack_hash,
    compute_schema_fingerprint,
    derive_advisory_lock_id,
    scan_pack_for_secrets,
    validate_project_id,
    validate_regex_patterns,
)

ENV_PROJECT_PACK = "PROJECT_PACK"
PACKS_DIR_NAME = "packs"
VAR_DIR_NAME = "var"
MANIFEST_FILENAME = "manifest.yaml"
PROJECT_FILENAME = "project.yaml"
ROUTING_FILENAME = "routing.yaml"
EVIDENCE_POLICY_FILENAME = "evidence_policy.yaml"
RETRIEVAL_FILENAME = "retrieval.yaml"
GLOSSARY_FILENAME = "glossary.yaml"

_PACK_YAML_FILES = (
    MANIFEST_FILENAME,
    PROJECT_FILENAME,
    ROUTING_FILENAME,
    EVIDENCE_POLICY_FILENAME,
    RETRIEVAL_FILENAME,
    GLOSSARY_FILENAME,
)


def default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def build_runtime_paths(project_id: str, var_root: Path) -> RuntimePaths:
    """构建隔离于 var/<project_id>/ 的全部运行态文件路径。"""
    root = (var_root / project_id).resolve()
    data_store = root / "data_store"
    return RuntimePaths(
        root=root,
        data_store=data_store,
        eval_e2e_runs=root / "eval_e2e_runs",
        badcases_path=data_store / "badcases.jsonl",
        workbench_state_path=data_store / "workbench_state.json",
        eval_experiments_path=data_store / "eval_experiments.jsonl",
        sandbox_jobs_path=data_store / "sandbox_build_jobs.jsonl",
        team_memory_path=data_store / "TEAM_MEMORY.md",
        sql_examples_path=data_store / "SQL_EXAMPLES.yaml",
        knowledge_gaps_path=data_store / "knowledge_gaps.jsonl",
        golden_qa_path=data_store / "golden_qa.jsonl",
        retrieval_config_path=data_store / "retrieval_config.json",
        parents_path=data_store / "parents.json",
        feedback_dir=root / "feedback",
        draft_dir=root / "draft",
        releases_dir=root / "releases",
        active_release_path=root / "active_release.json",
    )


def resolve_pack_dir(project_pack: str, base_dir: Path | None = None) -> Path:
    """解析 PROJECT_PACK 为合法目录（支持 packs/<name> 或显式路径，失败直接报错不回退）。"""
    clean = (project_pack or "").strip()
    if not clean:
        raise PackNotFoundError("PROJECT_PACK 未指定")
    root = (base_dir or default_repo_root()).resolve()
    direct = Path(clean)
    candidates = [direct] if direct.is_absolute() else [root / PACKS_DIR_NAME / clean, root / clean]
    for candidate in candidates:
        if candidate.is_dir() and (candidate / MANIFEST_FILENAME).is_file():
            return candidate.resolve()
    raise PackNotFoundError(
        f"无法定位有效 Project Pack '{clean}'（缺少目录或 {MANIFEST_FILENAME}），拒绝静默回退演示包"
    )


def _read_yaml_file(path: Path, required: bool) -> tuple[dict[str, Any], bytes, str]:
    if not path.is_file():
        if required:
            raise PackNotFoundError(f"Pack 缺少必要配置文件: {path}")
        return {}, b"", ""
    raw_bytes = path.read_bytes()
    raw_text = raw_bytes.decode("utf-8")
    try:
        parsed = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise PackValidationError(f"YAML 解析失败 ({path.name}): {exc}") from exc
    if parsed is None:
        return {}, raw_bytes, raw_text
    if not isinstance(parsed, dict):
        raise PackValidationError(f"Pack 配置文件顶层必须为映射对象: {path.name}")
    return parsed, raw_bytes, raw_text


def _parse_table_manifest(pack_dir: Path, rel_path: str) -> tuple[TableManifestSummary, bytes]:
    if not rel_path.strip():
        return TableManifestSummary(), b""
    path = Path(rel_path)
    full = path if path.is_absolute() else (pack_dir / path).resolve()
    if not full.is_file():
        raise PackNotFoundError(f"Pack 声明的 TABLE_MANIFEST 不存在: {full}")
    raw_bytes = full.read_bytes()
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PackValidationError(f"TABLE_MANIFEST JSON 解析失败 ({full}): {exc}") from exc
    tables = _extract_table_summaries(payload)
    fingerprint = compute_schema_fingerprint(raw_bytes)
    database = str(payload.get("database") or "") if isinstance(payload, dict) else ""
    summary = TableManifestSummary(
        database=database,
        table_count=len(tables),
        tables=tuple(tables),
        schema_fingerprint=fingerprint,
    )
    return summary, raw_bytes


def _extract_table_summaries(payload: Any) -> list[TableSummary]:
    if not isinstance(payload, dict):
        return []
    raw_tables = payload.get("tables") or []
    result: list[TableSummary] = []
    for item in raw_tables:
        if not isinstance(item, dict):
            continue
        t_name = str(item.get("table_name") or item.get("name") or "").strip()
        if not t_name:
            continue
        cols = _extract_columns(item.get("columns") or [])
        pk_raw = item.get("pk_columns") or item.get("primary_key") or ()
        pk_tuple = (str(pk_raw),) if isinstance(pk_raw, str) else tuple(str(x) for x in pk_raw)
        result.append(
            TableSummary(
                name=t_name,
                comment=str(item.get("table_comment") or item.get("comment") or item.get("purpose") or ""),
                domain=str(item.get("domain") or ""),
                pk_columns=pk_tuple,
                columns=tuple(cols),
            )
        )
    return result


def _extract_columns(raw_cols: Any) -> list[TableColumnSummary]:
    cols: list[TableColumnSummary] = []
    for col in raw_cols:
        if isinstance(col, str):
            cols.append(TableColumnSummary(name=col))
        elif isinstance(col, dict) and col.get("name"):
            cols.append(
                TableColumnSummary(
                    name=str(col["name"]),
                    data_type=str(col.get("type") or col.get("data_type") or ""),
                    comment=str(col.get("comment") or ""),
                    unit=str(col.get("unit") or ""),
                )
            )
    return cols


def load_required_project_context(
    project_pack: str,
    base_dir: Path | None = None,
    var_root: Path | None = None,
) -> ProjectContext:
    """严格加载并校验 Project Pack，构建不可变 ProjectContext。"""
    root = (base_dir or default_repo_root()).resolve()
    pack_dir = resolve_pack_dir(project_pack, base_dir=root)
    parsed_files: dict[str, dict[str, Any]] = {}
    raw_bytes_map: dict[str, bytes] = {}
    raw_texts: dict[str, str] = {}

    for fname in _PACK_YAML_FILES:
        required = fname in {MANIFEST_FILENAME, PROJECT_FILENAME}
        parsed, raw_b, raw_t = _read_yaml_file(pack_dir / fname, required=required)
        parsed_files[fname] = parsed
        if raw_b:
            raw_bytes_map[fname] = raw_b
            raw_texts[fname] = raw_t

    scan_pack_for_secrets(parsed_files, raw_texts)

    try:
        manifest = PackManifest.model_validate(parsed_files[MANIFEST_FILENAME])
        validate_project_id(manifest.project_id)
        project = ProjectProfile.model_validate(parsed_files[PROJECT_FILENAME])
        routing = RoutingConfig.model_validate(parsed_files[ROUTING_FILENAME])
        evidence = EvidencePolicy.model_validate(parsed_files[EVIDENCE_POLICY_FILENAME])
        retrieval = RetrievalPackConfig.model_validate(parsed_files[RETRIEVAL_FILENAME])
        glossary = GlossaryConfig.model_validate(parsed_files[GLOSSARY_FILENAME])
    except ValidationError as exc:
        raise PackValidationError(f"Pack 校验失败 ({pack_dir.name}): {exc}") from exc

    validate_regex_patterns(
        [
            ("routing.table_name_pattern", routing.table_name_pattern),
            ("routing.config_id_pattern", routing.config_id_pattern),
        ]
    )

    table_manifest, manifest_bytes = _parse_table_manifest(pack_dir, project.table_manifest_path)
    if manifest_bytes:
        raw_bytes_map["TABLE_MANIFEST.json"] = manifest_bytes

    pack_hash = compute_pack_hash(raw_bytes_map)
    lock_id = derive_advisory_lock_id(manifest.project_id, retrieval.advisory_lock_seed)
    resolved_var = (var_root or (root / VAR_DIR_NAME)).resolve()
    runtime_paths = build_runtime_paths(manifest.project_id, resolved_var)

    return ProjectContext(
        pack_dir=pack_dir,
        manifest=manifest,
        project=project,
        routing=routing,
        evidence_policy=evidence,
        retrieval=retrieval,
        glossary=glossary,
        table_manifest=table_manifest,
        pack_hash=pack_hash,
        schema_fingerprint=table_manifest.schema_fingerprint,
        advisory_lock_id=lock_id,
        runtime_paths=runtime_paths,
    )


def load_project_context(
    project_pack: str | None = None,
    base_dir: Path | None = None,
    var_root: Path | None = None,
) -> ProjectContext | None:
    """按参数或环境变量 PROJECT_PACK 加载上下文；未设置时返回 None，设置非法值直接抛错。"""
    effective = project_pack if project_pack is not None else os.getenv(ENV_PROJECT_PACK, "")
    if not effective.strip():
        return None
    return load_required_project_context(effective, base_dir=base_dir, var_root=var_root)


def validate_service_handshake(
    expected_project_id: str,
    remote_health: dict[str, Any],
    service_name: str,
) -> None:
    """校验下游服务 /health 返回的 project_id 与当前实例一致，错配直接拒启。"""
    expected = (expected_project_id or "").strip()
    if not expected:
        return
    remote_pid = str(remote_health.get("project_id") or "").strip()
    if not remote_pid:
        raise ProjectHandshakeMismatchError(
            f"下游服务 {service_name} 未在 /health 返回 project_id（当前实例期望 '{expected}'）"
        )
    if remote_pid != expected:
        raise ProjectHandshakeMismatchError(
            f"跨服务 project_id 错配: 当前实例为 '{expected}'，但 {service_name} 返回 '{remote_pid}'"
        )
