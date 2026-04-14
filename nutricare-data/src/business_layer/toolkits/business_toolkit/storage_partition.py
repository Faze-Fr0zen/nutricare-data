from pathlib import Path

from .path_policy import resolve_under_root

PARTITION_DEPTH = 2
PARTITION_WIDTH = 2
PARTITION_PREFIX = "_p"


def build_partitioned_relative_path(normalized_relative_path: str) -> str:
    """
    将逻辑相对路径映射为分区后的物理路径，降低单目录文件数过大的风险。
    """
    path_obj = Path(normalized_relative_path)
    parent = path_obj.parent
    name = path_obj.name
    digest = _calculate_digest(normalized_relative_path)
    buckets = [
        digest[i * PARTITION_WIDTH : (i + 1) * PARTITION_WIDTH]
        for i in range(PARTITION_DEPTH)
    ]
    partition_dir = Path(PARTITION_PREFIX, *buckets)
    if str(parent) == ".":
        return str(partition_dir / name).replace("\\", "/")
    return str(parent / partition_dir / name).replace("\\", "/")


def resolve_physical_path(root: Path, normalized_relative_path: str) -> Path:
    """
    逻辑路径 -> 物理路径：
    - 优先使用分区路径，避免单目录文件数过大；
    - 兼容旧数据：若旧路径已存在则优先返回旧路径。
    """
    legacy_path = resolve_under_root(root, normalized_relative_path)
    if legacy_path.exists():
        return legacy_path
    partitioned = build_partitioned_relative_path(normalized_relative_path)
    return resolve_under_root(root, partitioned)


def _calculate_digest(value: str) -> str:
    # 延迟导入以保持模块边界清晰，避免在加载时引入不必要依赖。
    import hashlib

    return hashlib.md5(value.encode("utf-8")).hexdigest()
