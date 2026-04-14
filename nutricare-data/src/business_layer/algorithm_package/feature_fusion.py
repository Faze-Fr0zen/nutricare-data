from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from numba import njit

from .hash_layout import resolve_fused_layout
from .multi_feature_hash import HashConfig


class FusionConfig:
    def __init__(
        self,
        w_phash: float = 0.45,
        w_dhash: float = 0.35,
        w_block: float = 0.20,
        center_weight: float = 1.2,
        edge_weight: float = 0.8,
        strict_threshold: float = 0.20,
    ) -> None:
        self.w_phash = w_phash
        self.w_dhash = w_dhash
        self.w_block = w_block
        self.center_weight = center_weight
        self.edge_weight = edge_weight
        self.strict_threshold = strict_threshold


class ShardConfig:
    def __init__(
        self,
        core_page_ratio: float = 0.6,
        core_page_min: int = 2,
        core_page_max: int = 6,
        use_all_pages: bool = False,
        window_step: int = 1,
        page_count_penalty: float = 0.08,
        dup_page_penalty: float = 0.03,
    ) -> None:
        self.core_page_ratio = core_page_ratio
        self.core_page_min = core_page_min
        self.core_page_max = core_page_max
        self.use_all_pages = use_all_pages
        self.window_step = window_step
        self.page_count_penalty = page_count_penalty
        self.dup_page_penalty = dup_page_penalty


def build_block_weights(rows: int, cols: int, center_weight: float, edge_weight: float) -> np.ndarray:
    weights = np.zeros((rows, cols), dtype=np.float32)
    center_y = (rows - 1) / 2.0
    center_x = (cols - 1) / 2.0
    max_dist = np.sqrt(center_y * center_y + center_x * center_x) + 1e-8
    for r in range(rows):
        for c in range(cols):
            dist = np.sqrt((r - center_y) ** 2 + (c - center_x) ** 2)
            alpha = dist / max_dist
            weights[r, c] = center_weight * (1.0 - alpha) + edge_weight * alpha
    return weights.reshape(-1)


def fuse_hash_bits(features: Dict[str, np.ndarray]) -> np.ndarray:
    return np.concatenate([features["phash"], features["dhash"], features["block"]]).astype(np.uint8)


@njit(cache=True)
def _weighted_hamming_numba(
    a: np.ndarray,
    b: np.ndarray,
    phash_len: int,
    dhash_len: int,
    block_len: int,
    w_phash: float,
    w_dhash: float,
    w_block: float,
    block_weights: np.ndarray,
) -> float:
    phash_dist = 0.0
    dhash_dist = 0.0
    block_dist = 0.0

    for i in range(phash_len):
        if a[i] != b[i]:
            phash_dist += 1.0
    for i in range(dhash_len):
        idx = phash_len + i
        if a[idx] != b[idx]:
            dhash_dist += 1.0
    for i in range(block_len):
        idx = phash_len + dhash_len + i
        if a[idx] != b[idx]:
            block_dist += block_weights[i]

    phash_norm = phash_dist / max(1, phash_len)
    dhash_norm = dhash_dist / max(1, dhash_len)
    block_norm = block_dist / (block_weights.sum() + 1e-8)
    return w_phash * phash_norm + w_dhash * dhash_norm + w_block * block_norm


def weighted_hamming_distance(
    hash_a: np.ndarray,
    hash_b: np.ndarray,
    fusion_cfg: FusionConfig,
    block_weights: np.ndarray,
    phash_len: int,
    dhash_len: int,
    block_len: int,
) -> float:
    expected_total = phash_len + dhash_len + block_len
    if hash_a.size != expected_total or hash_b.size != expected_total:
        raise ValueError(
            "hash bits length mismatch: expected={0}, got_a={1}, got_b={2}".format(
                expected_total, hash_a.size, hash_b.size
            )
        )
    return float(
        _weighted_hamming_numba(
            hash_a.astype(np.uint8),
            hash_b.astype(np.uint8),
            phash_len,
            dhash_len,
            block_len,
            fusion_cfg.w_phash,
            fusion_cfg.w_dhash,
            fusion_cfg.w_block,
            block_weights.astype(np.float32),
        )
    )


def select_core_page_indices(page_count: int, shard_cfg: Optional[ShardConfig] = None) -> List[int]:
    cfg = shard_cfg or ShardConfig()
    if page_count <= 0:
        return []
    if cfg.use_all_pages:
        return list(range(page_count))
    if page_count <= cfg.core_page_min:
        return list(range(page_count))

    core_count = int(round(page_count * cfg.core_page_ratio))
    core_count = max(cfg.core_page_min, min(cfg.core_page_max, core_count))
    core_count = min(core_count, page_count)
    if core_count == 1:
        return [page_count // 2]

    positions = np.linspace(0, page_count - 1, core_count)
    indices = sorted(set(int(round(v)) for v in positions))
    while len(indices) < core_count:
        for i in range(page_count):
            if i not in indices:
                indices.append(i)
                if len(indices) == core_count:
                    break
    return sorted(indices)


def _duplicate_rate(indices: Sequence[int]) -> float:
    if len(indices) <= 1:
        return 0.0
    unique_count = len(set(indices))
    return float(len(indices) - unique_count) / float(len(indices))


def compare_documents_by_sliding_window(
    doc_a_hashes: Sequence[np.ndarray],
    doc_b_hashes: Sequence[np.ndarray],
    fusion_cfg: Optional[FusionConfig] = None,
    shard_cfg: Optional[ShardConfig] = None,
    hash_cfg: Optional[HashConfig] = None,
) -> Tuple[float, Dict[str, float]]:
    fcfg = fusion_cfg or FusionConfig()
    scfg = shard_cfg or ShardConfig()

    len_a, len_b = len(doc_a_hashes), len(doc_b_hashes)
    if len_a == 0 or len_b == 0:
        return 1.0, {"window_distance": 1.0, "page_penalty": 0.0, "dup_penalty": 0.0}

    sample_hash_len = int(doc_a_hashes[0].size)
    phash_len, dhash_len, block_len, rows, cols = resolve_fused_layout(
        hash_cfg, sample_hash_len=sample_hash_len
    )
    block_weights = build_block_weights(rows, cols, fcfg.center_weight, fcfg.edge_weight)

    if len_a <= len_b:
        short_hashes, long_hashes = doc_a_hashes, doc_b_hashes
    else:
        short_hashes, long_hashes = doc_b_hashes, doc_a_hashes

    short_page_count = len(short_hashes)
    core_indices = select_core_page_indices(short_page_count, scfg)
    short_core = [short_hashes[i] for i in core_indices]
    core_size = len(short_core)
    if core_size == 0:
        return 1.0, {"window_distance": 1.0, "page_penalty": 0.0, "dup_penalty": 0.0}

    # Keep relative page structure: core index k in short doc maps to start + k in long doc.
    max_start = max(0, len(long_hashes) - short_page_count)
    step = max(1, scfg.window_step)
    best = 1.0
    best_map = []

    window_starts = list(range(0, max_start + 1, step))
    if window_starts and window_starts[-1] != max_start:
        window_starts.append(max_start)

    for start in window_starts:
        distances = []
        mapped_indices = []
        for i, h_short in enumerate(short_core):
            long_idx = start + core_indices[i]
            h_long = long_hashes[long_idx]
            d = weighted_hamming_distance(
                h_short,
                h_long,
                fcfg,
                block_weights,
                phash_len=phash_len,
                dhash_len=dhash_len,
                block_len=block_len,
            )
            distances.append(d)
            mapped_indices.append(long_idx)
        win_dist = float(np.mean(np.array(distances, dtype=np.float32)))
        if win_dist < best:
            best = win_dist
            best_map = mapped_indices

    page_penalty = scfg.page_count_penalty * abs(len_a - len_b) / float(max(len_a, len_b))
    dup_penalty = scfg.dup_page_penalty * _duplicate_rate(best_map)
    total = best + page_penalty + dup_penalty
    detail = {"window_distance": best, "page_penalty": page_penalty, "dup_penalty": dup_penalty}
    return float(total), detail


def is_recall_match(distance: float, fusion_cfg: Optional[FusionConfig] = None) -> bool:
    cfg = fusion_cfg or FusionConfig()
    return distance <= cfg.strict_threshold
