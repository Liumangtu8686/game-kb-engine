"""文档内嵌图片只读静态资源路由（支持可配置目录与严格路径穿越校验）。"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse

from engine.config import BASE_DIR
from engine.exceptions import LLMAppError

router = APIRouter(prefix="/api", tags=["doc-assets"])
_ALLOWED_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"})


def _parse_asset_roots(dirs_spec: str) -> list[Path]:
    """将配置中的逗号分隔目录解析为绝对路径列表。"""
    roots: list[Path] = []
    for raw in (dirs_spec or "").split(","):
        item = raw.strip()
        if not item:
            continue
        p = Path(item)
        roots.append(p if p.is_absolute() else (BASE_DIR / p))
    return roots


def _resolve_doc_asset(doc_id: str, rel_path: str, asset_roots: list[Path]) -> Path:
    """将 (doc_id, 相对图片路径) 安全解析为可访问图片路径。"""
    clean_rel = rel_path.strip().lstrip("/\\")
    if not clean_rel:
        raise LLMAppError("图片路径不能为空", code="invalid_asset_path", status_code=400)
    if Path(clean_rel).suffix.lower() not in _ALLOWED_IMAGE_EXTS:
        raise LLMAppError("不支持的图片格式", code="invalid_asset_type", status_code=400)

    stem = Path(doc_id.strip()).stem if doc_id.strip() else ""
    for root in asset_roots:
        if not root.exists():
            continue
        root_resolved = root.resolve()
        candidates = [root / stem / clean_rel] if stem else []
        candidates.append(root / clean_rel)
        for cand in candidates:
            resolved = cand.resolve()
            if not resolved.is_relative_to(root_resolved):
                continue
            if resolved.is_file():
                return resolved

    raise LLMAppError(f"未找到文档图片: {clean_rel}", code="asset_not_found", status_code=404)


@router.get("/doc-assets")
async def get_doc_asset(
    request: Request,
    doc_id: str = Query(default=""),
    path: str = Query(..., min_length=1),
) -> FileResponse:
    """安全返回知识库文档引用的图片资源（目录由 DOC_ASSETS_DIRS 配置）。"""
    dirs_spec = getattr(request.app.state.settings, "doc_assets_dirs", "data,docs")
    target = _resolve_doc_asset(
        doc_id=doc_id,
        rel_path=path,
        asset_roots=_parse_asset_roots(dirs_spec),
    )
    return FileResponse(target)
