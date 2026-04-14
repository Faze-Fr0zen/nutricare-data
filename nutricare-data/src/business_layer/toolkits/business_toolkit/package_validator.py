"""
代码包校验：先找入口文件（main.py），再在其同目录下找依赖文件（requirements.txt）。
入口文件在解压目录内最多 3 层查找，深度最浅、同深度按路径排序取第一个。
"""
from pathlib import Path

# 合法代码包必须包含的文件
REQUIREMENTS_FILE = "requirements.txt"
ENTRY_FILE = "main.py"
# 最多搜索层数（0=仅根目录，1=根+一层子目录，依此类推）
MAX_DEPTH = 3


def _depth_of_file(root: Path, file_path: Path) -> int:
    """文件相对 root 的深度：根目录下为 0，一层子目录下为 1，依此类推。"""
    try:
        rel = file_path.resolve().relative_to(root.resolve())
    except ValueError:
        return -1
    parts = rel.parts
    return len(parts) - 1 if parts else 0


def _find_candidates(root: Path, filename: str, max_depth: int) -> list[tuple[int, Path]]:
    """在 root 下最多 max_depth 层内查找名为 filename 的文件，返回 [(depth, path), ...]。"""
    root = root.resolve()
    candidates: list[tuple[int, Path]] = []
    for path in root.rglob(filename):
        if not path.is_file():
            continue
        depth = _depth_of_file(root, path)
        if depth < 0 or depth > max_depth:
            continue
        candidates.append((depth, path))
    return candidates


def _pick_shallowest_then_first(candidates: list[tuple[int, Path]]) -> Path | None:
    """深度最浅优先，同深度按路径字符串排序取第一个。"""
    if not candidates:
        return None
    candidates.sort(key=lambda x: (x[0], str(x[1])))
    return candidates[0][1]


def validate_package(extracted_dir: Path) -> Path:
    """
    校验解压后的代码包是否合法：先找入口文件（main.py），再在其同目录下找依赖文件（requirements.txt）。
    入口文件选取规则：在最多 MAX_DEPTH 层内深度最浅，同深度按路径排序取第一个。

    :param extracted_dir: 解压后的目录绝对路径
    :return: 选中的入口文件（main.py）的 Path
    :raises ValueError: 缺少入口文件或同目录下缺少依赖文件时说明原因
    """
    extracted_dir = Path(extracted_dir)
    if not extracted_dir.is_dir():
        raise ValueError("解压目录无效")

    entry_candidates = _find_candidates(extracted_dir, ENTRY_FILE, MAX_DEPTH)
    entry_path = _pick_shallowest_then_first(entry_candidates)
    if entry_path is None:
        raise ValueError(f"代码包在 {MAX_DEPTH + 1} 层内缺少入口文件 {ENTRY_FILE}")

    req_path = entry_path.resolve().parent / REQUIREMENTS_FILE
    if not req_path.is_file():
        raise ValueError(
            f"入口文件 {ENTRY_FILE} 所在目录下缺少依赖文件 {REQUIREMENTS_FILE}，"
            f"当前入口位于 {entry_path.parent}"
        )

    return entry_path
