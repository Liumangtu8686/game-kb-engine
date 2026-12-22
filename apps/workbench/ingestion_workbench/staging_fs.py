"""暂存区与归档区安全文件操作辅助（ZipSlip 防护、路径穿越校验与原子写盘）。"""
from __future__ import annotations

from datetime import datetime, timezone
import io
from pathlib import Path
import shutil
import zipfile

from engine.config import (
    ALLOWED_IMAGE_EXTENSIONS,
    ALLOWED_UPLOAD_EXTENSIONS,
    BASE_DIR,
)
from engine.exceptions import DraftValidationError


def sanitize_upload_filename(filename: str) -> str:
    """校验上传文件名及扩展名合法性。"""
    clean = Path((filename or "").strip()).name
    if not clean or clean in {".", ".."}:
        raise DraftValidationError("上传文件名不能为空")
    ext = Path(clean).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise DraftValidationError(f"仅支持上传 .docx / .md / .zip 文件，当前: {ext or '无后缀'}")
    return clean


def validate_doc_id(doc_id: str) -> str:
    """校验线上文档 doc_id，防止路径穿越。"""
    clean = (doc_id or "").strip().replace("\\", "/").lstrip("/")
    if not clean or ".." in Path(clean).parts:
        raise DraftValidationError("非法的 doc_id 路径")
    return clean


def resolve_staging_dir(staging_dir_str: str) -> Path:
    """将草稿 staging_dir 字符串解析为绝对路径。"""
    path = Path(staging_dir_str)
    return path if path.is_absolute() else (BASE_DIR / path)


def _extract_zip_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo, target_root: Path) -> Path | None:
    if info.is_dir():
        return None
    rel = Path(info.filename)
    if rel.is_absolute() or ".." in rel.parts:
        raise DraftValidationError(f"压缩包包含非法路径: {info.filename}")
    dest = (target_root / rel).resolve()
    if not dest.is_relative_to(target_root):
        raise DraftValidationError(f"压缩包路径越界: {info.filename}")
    ext = dest.suffix.lower()
    if ext != ".md" and ext not in ALLOWED_IMAGE_EXTENSIONS:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(zf.read(info.filename))
    return dest if ext == ".md" else None


def _extract_zip_archive(zf: zipfile.ZipFile, target_root: Path) -> Path | None:
    md_path: Path | None = None
    for info in zf.infolist():
        extracted_md = _extract_zip_member(zf, info, target_root)
        if extracted_md is not None and md_path is None:
            md_path = extracted_md
    return md_path


def extract_zip_safely(content_bytes: bytes, target_dir: Path) -> Path | None:
    """安全解压 .zip 中的 .md 与图片资源（严防 ZipSlip 路径穿越）。"""
    target_root = target_dir.resolve()
    try:
        with zipfile.ZipFile(io.BytesIO(content_bytes)) as zf:
            return _extract_zip_archive(zf, target_root)
    except zipfile.BadZipFile as exc:
        raise DraftValidationError(f"损坏的 ZIP 文件: {exc}") from exc


def write_upload_to_staging(clean_name: str, content_bytes: bytes, staging_dir: Path) -> tuple[str, Path | None]:
    """将上传文件写入暂存目录，返回 (doc_id, markdown_path_or_none)。"""
    staging_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(clean_name).suffix.lower()
    if ext == ".zip":
        md_path = extract_zip_safely(content_bytes, staging_dir)
        if md_path is None:
            raise DraftValidationError("ZIP 压缩包中未找到任何 .md 文档")
        return md_path.name, md_path
    dest = staging_dir / clean_name
    dest.write_bytes(content_bytes)
    if ext == ".md":
        return clean_name, dest
    return f"{Path(clean_name).stem}.md", None


def find_staging_markdown(staging_dir: Path, doc_id: str) -> Path | None:
    """在暂存目录中查找主 Markdown 文件。"""
    if not staging_dir.exists():
        return None
    preferred = staging_dir / Path(doc_id).name
    if preferred.is_file() and preferred.suffix.lower() == ".md":
        return preferred
    md_files = sorted(staging_dir.rglob("*.md"))
    return md_files[0] if md_files else None


def list_staging_assets(staging_dir: Path) -> list[str]:
    """列出暂存目录中全部合法图片相对路径。"""
    if not staging_dir.exists():
        return []
    assets: list[str] = []
    for path in sorted(staging_dir.rglob("*")):
        if path.is_file() and path.suffix.lower() in ALLOWED_IMAGE_EXTENSIONS:
            assets.append(path.relative_to(staging_dir).as_posix())
    return assets


def resolve_safe_asset_path(staging_dir: Path, asset_path: str) -> Path:
    """严格校验并返回暂存目录内图片绝对路径。"""
    clean_rel = (asset_path or "").strip().replace("\\", "/").lstrip("/")
    rel_obj = Path(clean_rel)
    if not clean_rel or rel_obj.is_absolute() or ".." in rel_obj.parts:
        raise DraftValidationError("非法的图片资源路径")
    if rel_obj.suffix.lower() not in ALLOWED_IMAGE_EXTENSIONS:
        raise DraftValidationError("不支持的图片格式")
    root = staging_dir.resolve()
    candidate = (root / rel_obj).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        raise DraftValidationError(f"暂存图片不存在: {clean_rel}", status_code=404)
    return candidate


def atomic_write_text(target_path: Path, text: str) -> None:
    """原子写盘文本文件。"""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = target_path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(target_path)


def cleanup_staging_dir(staging_root: Path, staging_dir: Path) -> None:
    """安全删除暂存子目录（限定于 .staging 根目录内）。"""
    root = staging_root.resolve()
    resolved = staging_dir.resolve()
    if resolved.exists() and resolved.is_relative_to(root) and resolved != root:
        shutil.rmtree(resolved)


def archive_online_doc_files(data_root: Path, archive_root: Path, doc_id: str) -> str:
    """将线上文档与同名配图目录原子移动至 data/.archive/。"""
    root = data_root.resolve()
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    archive_dir = (archive_root / f"{Path(doc_id).stem}_{ts}").resolve()
    archived_any = False

    md_src = (root / doc_id).resolve()
    if md_src.is_relative_to(root) and md_src.is_file():
        archive_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(md_src), str(archive_dir / md_src.name))
        archived_any = True

    asset_src = (root / Path(doc_id).stem).resolve()
    if asset_src.is_relative_to(root) and asset_src.is_dir():
        archive_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(asset_src), str(archive_dir / asset_src.name))
        archived_any = True

    return str(archive_dir) if archived_any else ""
