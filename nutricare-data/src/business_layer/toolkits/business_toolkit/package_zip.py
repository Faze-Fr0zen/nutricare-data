"""
代码包解压与存档：仅支持 zip，解压到 config.LOCAL_STORAGE_PATH/packages/，
原始 zip 另存到 config.LOCAL_STORAGE_PATH/packages_zip/（命名与解压目录一致：timestamp_stem.zip）。
"""
import io
import zipfile
from pathlib import Path

from src import config

# zip 文件魔数（PK\x03\x04 或 PK\x05\x06 空 zip，或分卷压缩类型）
ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06",  b"PK\x07\x08")


def _is_zip_bytes(data: bytes) -> bool:
    """通过魔数判断是否为 zip 格式。"""
    return len(data) >= 4 and data[:4] in ZIP_MAGIC


def _safe_zip_extract(zf: zipfile.ZipFile, target_dir: Path) -> None:
    """
    安全解压：禁止路径穿越，只解压到 target_dir 内。
    处理非 UTF-8 文件名（zipfile 常见 cp437）。
    """
    target_dir = target_dir.resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    for info in zf.infolist():
        # 统一为 POSIX 风格，去掉末尾 slash 的目录项
        name = info.filename.replace("\\", "/").rstrip("/")
        if not name:
            continue
        # 禁止 .. 与绝对路径
        parts = Path(name).parts
        if ".." in parts or (parts and Path(name).is_absolute()):
            raise ValueError("代码包内存在非法路径，拒绝解压")
        dest = (target_dir / name).resolve()
        try:
            dest.relative_to(target_dir)
        except ValueError:
            raise ValueError("代码包内存在非法路径，拒绝解压")
        if info.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src:
                dest.write_bytes(src.read())


def extract_zip_to_packages(zip_bytes: bytes, target_path: str | Path) -> Path:
    """
    将 zip 解压到指定目标路径；若目标路径不存在则创建。

    :param zip_bytes: zip 文件字节内容
    :param target_path: 解压到的目标目录路径
    :return: 解压后的目录绝对路径
    :raises ValueError: 非 zip 或解压路径非法
    """
    if not _is_zip_bytes(zip_bytes):
        raise ValueError("上传的文件不是有效的 zip 压缩包")
    target_dir = Path(target_path).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        _safe_zip_extract(zf, target_dir)
    return target_dir


def save_zip_archive(zip_bytes: bytes, zip_target_path: str | Path) -> Path:
    """
    将原始 zip 保存到指定路径；若父目录不存在则创建。

    :param zip_bytes: zip 文件字节内容
    :param zip_target_path: zip 文件保存的目标路径（完整路径，含 .zip 文件名）
    :return: 写入后的 zip 文件绝对路径
    """
    target = Path(zip_target_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(zip_bytes)
    return target
