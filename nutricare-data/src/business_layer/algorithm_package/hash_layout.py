"""页级融合哈希的比特布局常量与解析（phash || dhash || block）。"""

from typing import Optional, Tuple

from .multi_feature_hash import HashConfig

# 与 multi_feature_hash 默认实现一致：8×8 低频 DCT → 64 bit
FIXED_PHASH_BITS = 64

# 默认 4×4 分块，每块 1 bit
FIXED_BLOCK_ROWS = 4
FIXED_BLOCK_COLS = 4
FIXED_BLOCK_BITS = FIXED_BLOCK_ROWS * FIXED_BLOCK_COLS


def min_total_bits_for_split() -> int:
    """LSH / 按总长反推时要求的最小 bit 数（至少 1 bit dHash）。"""
    return FIXED_PHASH_BITS + FIXED_BLOCK_BITS + 1


def split_total_bits(total_bits: int) -> Tuple[int, int, int]:
    """
    仅根据融合向量总长，反推三段长度（用于 LSH 分 band）。

    约定：phash 与 block 段长固定，dHash 段长 = 总长 − phash − block。
    """
    if total_bits < min_total_bits_for_split():
        raise ValueError(
            "invalid page hash bits length: got={0}, expected >= {1}".format(
                total_bits, min_total_bits_for_split()
            )
        )
    dhash_bits = total_bits - FIXED_PHASH_BITS - FIXED_BLOCK_BITS
    return FIXED_PHASH_BITS, dhash_bits, FIXED_BLOCK_BITS


def layout_from_hash_config(hash_cfg: HashConfig) -> Tuple[int, int, int, int, int]:
    """由 HashConfig 显式计算各段长度与 block 网格。"""
    phash_len = int(hash_cfg.phash_lowfreq_size) * int(hash_cfg.phash_lowfreq_size)
    dhash_len = int(hash_cfg.dhash_height) * max(1, int(hash_cfg.dhash_width) - 1)
    rows = int(hash_cfg.block_rows)
    cols = int(hash_cfg.block_cols)
    block_len = rows * cols
    return phash_len, dhash_len, block_len, rows, cols


def layout_from_sample_total_bits(sample_hash_len: int) -> Tuple[int, int, int, int, int]:
    """
    未传入 HashConfig 时：总长已知，固定 phash=64、block=16，网格 4×4，反推 dHash 长度。
    """
    if sample_hash_len < min_total_bits_for_split():
        raise ValueError(
            "invalid hash bits length: got={0}, expected >= {1}".format(
                sample_hash_len, min_total_bits_for_split()
            )
        )
    phash_len = FIXED_PHASH_BITS
    dhash_len = sample_hash_len - FIXED_PHASH_BITS - FIXED_BLOCK_BITS
    rows, cols = FIXED_BLOCK_ROWS, FIXED_BLOCK_COLS
    block_len = rows * cols
    return phash_len, dhash_len, block_len, rows, cols


def resolve_fused_layout(
    hash_cfg: Optional[HashConfig],
    sample_hash_len: Optional[int] = None,
) -> Tuple[int, int, int, int, int]:
    """
    精排用：优先 HashConfig；否则用样本向量总长推断（与 compare_hashes 默认路径一致）。
    返回 (phash_len, dhash_len, block_len, block_rows, block_cols)。
    """
    if hash_cfg is not None:
        return layout_from_hash_config(hash_cfg)
    if sample_hash_len is not None:
        return layout_from_sample_total_bits(sample_hash_len)
    raise ValueError("hash_cfg or sample_hash_len must be provided")
