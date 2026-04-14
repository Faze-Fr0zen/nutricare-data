"""
资料文件上传：保存到配置的资料库根目录（LOCAL_STORAGE_PATH + DOCUMENTS_DIR）。
"""
import os
import re
from pathlib import Path

import config
from src.business_layer.toolkits.business_toolkit.storage_partition import (
    build_partitioned_relative_path,
)


def _documents_base_dir() -> Path:
    """与 routes.doc_metadata._build_doc_abs_path 的根目录一致。"""
    storage_root = getattr(config, "LOCAL_STORAGE_PATH", "") or ""
    doc_root = getattr(config, "DOCUMENTS_DIR", "") or ""
    return Path(os.path.normpath(os.path.join(storage_root, doc_root))).resolve()


def _safe_storage_subdir(subdir: str) -> str:
    """禁止路径穿越，仅保留安全相对路径段。"""
    raw = (subdir or "").strip()
    if not raw:
        return ""

    s = raw.replace("\\", "/")
    if s.startswith("/") or re.match(r"^[a-zA-Z]:", s):
        raise ValueError("storage_subdir 非法")

    parts = [p for p in s.split("/") if p and p not in (".", "..")]
    if not parts:
        raise ValueError("storage_subdir 非法")

    normalized = str(Path(*parts))
    if not normalized.strip():
        raise ValueError("storage_subdir 非法")
    return normalized


def _safe_filename(name: str) -> str:
    """仅保留文件名，并去掉明显危险字符。"""
    base = Path(name or "").name.strip()
    if not base:
        raise ValueError("缺少有效文件名")
    base = re.sub(r"[^\w.\-()\s\u4e00-\u9fff]", "", base, flags=re.UNICODE).strip()
    if not base or base in (".", ".."):
        raise ValueError("文件名无效")
    return base


class DocumentUploadService:
    """将上传字节流写入资料库目录。"""

    def save(
        self,
        filename: str,
        contents: bytes,
        *,
        storage_subdir: str = "",
    ) -> dict:
        """
        保存上传文件。

        :param filename: 原始文件名
        :param contents: 文件内容
        :param storage_subdir: 资料库下子目录（可选），对应文档元数据 storage_subdir
        :return: storage_subdir、relative_path、absolute_path、size、original_filename
        """
        if contents is None:
            raise ValueError("文件内容为空")

        original = _safe_filename(filename)
        sub = _safe_storage_subdir(storage_subdir)
        base = _documents_base_dir()
        target_dir = (base / sub).resolve() if sub else base
        try:
            target_dir.relative_to(base)
        except ValueError:
            raise ValueError("storage_subdir 非法") from None

        target_dir.mkdir(parents=True, exist_ok=True)

        saved_name = original
        partitioned_relative_name = build_partitioned_relative_path(saved_name)
        dest = (target_dir / partitioned_relative_name).resolve()
        try:
            dest.relative_to(base)
        except ValueError:
            raise ValueError("保存路径非法") from None

        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(contents)

        return {
            "storage_subdir": sub,
            "relative_path": saved_name,
            "absolute_path": str(dest),
            "size": len(contents),
            "original_filename": original,
        }
