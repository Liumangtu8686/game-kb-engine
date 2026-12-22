"""受限文档清洗审核 Agent（禁止改写正文，仅输出结构化图注补丁与只读语义审查报告）。"""
from __future__ import annotations

import base64
import json
import logging
from pathlib import Path
import re
from typing import Any, Callable, Sequence

import httpx

from engine.ingestion.chunk_directives import strip_uncaptioned_placeholders
from engine.ingestion.config import (
    DEFAULT_CHUNK_MAX_CHARS,
    DEFAULT_CHUNK_MIN_CHARS,
    DEFAULT_VISION_TIMEOUT_SEC,
    UI_SCREENSHOT_EXAMPLE_NOTICE,
    UNCAPTIONED_MARKER,
    IngestionSettings,
)
from engine.ingestion.interfaces import BaseDocumentReviewAgent
from engine.ingestion.schemas import (
    AgentAuditReport,
    ImagePatch,
    ParsedDocumentBundle,
    ReviewAgentResult,
)

logger = logging.getLogger(__name__)

_RE_IMAGE_MD = re.compile(r"!\[([^\]]*)\]\(([^)\n]+)\)")
_RE_PLACEHOLDER = re.compile(r"\{[^}]{0,20}\}|TBD|待补充|待看图补充")
_RE_METRIC_NUM = re.compile(r"([\u4e00-\u9fa5A-Za-z_]{2,12})\s*[：:=为]\s*(\d+(?:\.\d+)?%?)")
_RE_PCT = re.compile(r"(\d+(?:\.\d+)?)%")
_FLOWCHART_HINTS = ("流程", "思维导图", "架构图", "时序图", "状态机", "flowchart", "diagram")

VisionCaller = Callable[[Path, str, str], dict[str, Any]]
AuditCaller = Callable[[str, str], dict[str, Any]]


def _is_flowchart_context(alt: str, caption: str) -> bool:
    combined = f"{alt} {caption}".lower()
    return any(hint in combined for hint in _FLOWCHART_HINTS)


def _enforce_ui_notice(patch: ImagePatch) -> ImagePatch:
    if not patch.is_ui_screenshot:
        return patch
    caption = patch.caption.strip()
    if UI_SCREENSHOT_EXAMPLE_NOTICE not in caption:
        caption = f"{caption}（{UI_SCREENSHOT_EXAMPLE_NOTICE}）" if caption else UI_SCREENSHOT_EXAMPLE_NOTICE
    alt = patch.alt.strip()
    if alt and UI_SCREENSHOT_EXAMPLE_NOTICE not in alt:
        alt = f"{alt}（{UI_SCREENSHOT_EXAMPLE_NOTICE}）"
    return patch.model_copy(update={"alt": alt, "caption": caption})


def _collect_uncaptioned_targets(markdown_text: str) -> list[dict[str, str]]:
    lines = markdown_text.splitlines()
    targets: list[dict[str, str]] = []
    seen_images: set[str] = set()
    for idx, line in enumerate(lines):
        match = _RE_IMAGE_MD.search(line)
        if not match:
            continue
        alt, img_rel = match.group(1).strip(), match.group(2).strip()
        window = "\n".join(lines[idx : min(len(lines), idx + 4)])
        if UNCAPTIONED_MARKER not in window and UNCAPTIONED_MARKER not in alt:
            continue
        if img_rel in seen_images:
            continue
        seen_images.add(img_rel)
        ctx = "\n".join(lines[max(0, idx - 2) : min(len(lines), idx + 3)])
        targets.append({"image": img_rel, "alt": alt, "context": ctx})
    return targets


def _apply_patches_deterministically(
    markdown_text: str,
    patches: Sequence[ImagePatch],
) -> str:
    patch_by_img = {p.image: p for p in patches}
    if not patch_by_img:
        return markdown_text
    lines = markdown_text.splitlines()
    out: list[str] = []
    active_patch: ImagePatch | None = None

    for line in lines:
        img_match = _RE_IMAGE_MD.search(line)
        if img_match:
            img_rel = img_match.group(2).strip()
            active_patch = patch_by_img.get(img_rel)
            if active_patch is not None:
                line = _RE_IMAGE_MD.sub(f"![{active_patch.alt}]({img_rel})", line, count=1)
            out.append(line)
            continue

        if active_patch is not None and UNCAPTIONED_MARKER in line:
            kind = "流程图转写" if not active_patch.is_ui_screenshot else f"界面示意图，{UI_SCREENSHOT_EXAMPLE_NOTICE}"
            out.append(f"> 图示说明（{kind}）：{active_patch.caption}")
            active_patch = None
            continue

        if line.strip():
            active_patch = None
        out.append(line)

    suffix = "\n" if markdown_text.endswith("\n") else ""
    return "\n".join(out) + suffix


def _detect_numeric_risks(markdown_text: str) -> list[str]:
    risks: list[str] = []
    seen_metrics: dict[str, set[str]] = {}
    for line in markdown_text.splitlines():
        for name, val in _RE_METRIC_NUM.findall(line):
            seen_metrics.setdefault(name, set()).add(val)
        for pct_str in _RE_PCT.findall(line):
            if float(pct_str) > 100.0:
                risks.append(f"疑似异常百分比数值: {pct_str}%")
    for name, vals in sorted(seen_metrics.items()):
        if len(vals) > 1:
            risks.append(f"同名数值指标 '{name}' 出现多个不同取值: {sorted(vals)}")
    return risks[:20]


def _detect_chunk_split_risks(
    bundle: ParsedDocumentBundle | None,
    max_chars: int,
    min_chars: int,
) -> list[str]:
    if bundle is None:
        return []
    active = [c for c in bundle.children if not c.is_ignored]
    risks: list[str] = []
    for child in active:
        if child.char_len > max_chars:
            risks.append(f"切片 {child.child_id} ({child.heading_path}) 长度 {child.char_len} 超过建议上限 {max_chars}，建议检查是否需要 <!-- chunk:split -->")
        elif len(active) > 1 and child.char_len < min_chars and child.char_len > 0:
            risks.append(f"切片 {child.child_id} ({child.heading_path}) 长度仅 {child.char_len} 字符，可考虑 <!-- chunk:merge-next -->")
    return risks[:20]


def _default_openai_vision_caller(
    settings: IngestionSettings,
) -> VisionCaller | None:
    provider = settings.vision_provider.strip().lower()
    api_key = settings.vision_api_key.strip()
    if not provider or not api_key:
        return None
    model = settings.vision_model.strip() or "gpt-4o-mini"
    base_url = (settings.vision_base_url.strip() or "https://api.openai.com/v1").rstrip("/")

    def _call(image_path: Path, alt: str, context: str) -> dict[str, Any]:
        b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
        ext = image_path.suffix.lstrip(".").lower() or "png"
        prompt = (
            "你是游戏策划文档图注助手。严禁重写正文，仅返回 JSON："
            '{"alt": "...", "caption": "...", "is_ui_screenshot": true}。'
            f"上下文：\n{context}\n当前 alt：{alt}"
        )
        body = {
            "model": model,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/{ext};base64,{b64}"}},
                    ],
                }
            ],
            "temperature": 0.1,
        }
        headers = {"Authorization": f"Bearer {api_key}"}
        with httpx.Client(trust_env=False, timeout=DEFAULT_VISION_TIMEOUT_SEC) as client:
            resp = client.post(f"{base_url}/chat/completions", json=body, headers=headers)
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return dict(json.loads(content))

    return _call


class RestrictedDocumentReviewAgent(BaseDocumentReviewAgent):
    """受限文档审核 Agent：严禁重写正文，仅执行 Task A 图注补丁与 Task B 只读巡检。"""

    def __init__(
        self,
        settings: IngestionSettings | None = None,
        vision_caller: VisionCaller | None = None,
        audit_caller: AuditCaller | None = None,
    ) -> None:
        self._settings = settings or IngestionSettings()
        self._vision_caller = vision_caller or _default_openai_vision_caller(self._settings)
        self._audit_caller = audit_caller

    def review(
        self,
        doc_id: str,
        markdown_text: str,
        staging_dir: Path,
        clean_stats: dict[str, Any] | None = None,
        bundle: ParsedDocumentBundle | None = None,
    ) -> ReviewAgentResult:
        warnings: list[str] = []
        patches = self._run_task_a_image_patches(markdown_text, staging_dir, warnings)
        patched_md = _apply_patches_deterministically(markdown_text, patches)
        self._persist_patched_staging_md(doc_id, staging_dir, patched_md)
        _, uncaptioned_count = strip_uncaptioned_placeholders(patched_md)
        audit_report = self._run_task_b_audit(
            doc_id, patched_md, clean_stats or {}, bundle, warnings
        )
        return ReviewAgentResult(
            image_patches=patches,
            audit_report=audit_report,
            patched_markdown=patched_md,
            uncaptioned_image_count=uncaptioned_count,
            warnings=warnings,
        )

    def _run_task_a_image_patches(
        self,
        markdown_text: str,
        staging_dir: Path,
        warnings: list[str],
    ) -> list[ImagePatch]:
        targets = _collect_uncaptioned_targets(markdown_text)
        if not targets:
            return []
        if self._vision_caller is None:
            warnings.append("未配置视觉模型(INGESTION_VISION_PROVIDER/API_KEY)，使用确定性默认图注兜底")
        patches: list[ImagePatch] = []
        for target in targets:
            patches.append(self._build_single_patch(target, staging_dir, warnings))
        return patches

    def _build_single_patch(
        self,
        target: dict[str, str],
        staging_dir: Path,
        warnings: list[str],
    ) -> ImagePatch:
        img_rel = target["image"]
        alt = target["alt"]
        img_path = staging_dir / img_rel
        if self._vision_caller is None or not img_path.exists():
            is_ui = not _is_flowchart_context(alt, target["context"])
            fallback_cap = f"{alt or Path(img_rel).stem}功能界面示意"
            return _enforce_ui_notice(
                ImagePatch(
                    image=img_rel,
                    alt=alt or Path(img_rel).stem,
                    caption=fallback_cap,
                    is_ui_screenshot=is_ui,
                    used_fallback=True,
                )
            )
        try:
            raw = self._vision_caller(img_path, alt, target["context"])
            p_alt = str(raw.get("alt") or alt or Path(img_rel).stem).strip()
            p_cap = str(raw.get("caption") or p_alt).strip()
            is_ui = bool(raw.get("is_ui_screenshot", not _is_flowchart_context(p_alt, p_cap)))
            return _enforce_ui_notice(
                ImagePatch(image=img_rel, alt=p_alt, caption=p_cap, is_ui_screenshot=is_ui)
            )
        except Exception as exc:
            logger.warning("vision patch failed image=%s err=%s", img_rel, exc)
            warnings.append(f"图片 {img_rel} 视觉解析失败已回退兜底: {exc}")
            return _enforce_ui_notice(
                ImagePatch(
                    image=img_rel,
                    alt=alt or Path(img_rel).stem,
                    caption=f"{alt or Path(img_rel).stem}界面示意",
                    is_ui_screenshot=True,
                    used_fallback=True,
                )
            )

    def _persist_patched_staging_md(
        self,
        doc_id: str,
        staging_dir: Path,
        patched_md: str,
    ) -> None:
        if not staging_dir.exists():
            return
        target_md = staging_dir / doc_id
        if target_md.exists():
            target_md.write_text(patched_md, encoding="utf-8")

    def _run_task_b_audit(
        self,
        doc_id: str,
        markdown_text: str,
        clean_stats: dict[str, Any],
        bundle: ParsedDocumentBundle | None,
        warnings: list[str],
    ) -> AgentAuditReport:
        heading_fixes = list(clean_stats.get("heading_fixes", []))
        placeholders = sorted(set(_RE_PLACEHOLDER.findall(markdown_text)))
        numeric_risks = _detect_numeric_risks(markdown_text)
        split_risks = _detect_chunk_split_risks(
            bundle,
            max_chars=self._settings.chunk_max_chars if self._settings else DEFAULT_CHUNK_MAX_CHARS,
            min_chars=self._settings.chunk_min_chars if self._settings else DEFAULT_CHUNK_MIN_CHARS,
        )
        naming_issues: list[str] = []
        if self._audit_caller is not None:
            self._merge_optional_llm_audit(
                doc_id, markdown_text, numeric_risks, split_risks, naming_issues, warnings
            )
        return AgentAuditReport(
            heading_fixes=heading_fixes,
            placeholders=placeholders,
            numeric_risks=numeric_risks,
            chunk_split_risks=split_risks,
            naming_inconsistencies=naming_issues,
            warnings=list(warnings),
        )

    def _merge_optional_llm_audit(
        self,
        doc_id: str,
        markdown_text: str,
        numeric_risks: list[str],
        split_risks: list[str],
        naming_issues: list[str],
        warnings: list[str],
    ) -> None:
        assert self._audit_caller is not None
        try:
            extra = self._audit_caller(doc_id, markdown_text)
        except Exception as exc:
            logger.warning("optional audit caller failed doc_id=%s err=%s", doc_id, exc)
            warnings.append(f"只读语义巡检扩展调用失败: {exc}")
            return
        for key, dest in (
            ("numeric_risks", numeric_risks),
            ("chunk_split_risks", split_risks),
            ("naming_inconsistencies", naming_issues),
        ):
            for item in extra.get(key, []) or []:
                if str(item) not in dest:
                    dest.append(str(item))
