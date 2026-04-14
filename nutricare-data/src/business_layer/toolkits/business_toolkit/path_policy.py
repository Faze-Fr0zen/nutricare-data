from pathlib import Path


def resolve_under_root(root: Path, relative_path: str) -> Path:
    """
    将相对路径解析到根目录下，并拒绝目录穿越。
    """
    root_resolved = Path(root).resolve()
    normalized = str(relative_path or "").replace("\\", "/").strip("/")
    candidate = (root_resolved / normalized).resolve()
    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError("Path escapes root directory") from exc
    return candidate
