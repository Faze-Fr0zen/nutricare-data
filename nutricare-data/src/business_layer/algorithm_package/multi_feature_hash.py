from typing import Dict, Optional

import cv2
import numpy as np


class HashConfig:
    def __init__(
        self,
        phash_resize: int = 32,
        dhash_width: int = 9,
        dhash_height: int = 8,
    ) -> None:
        self.phash_resize = phash_resize
        self.phash_lowfreq_size = 8
        self.dhash_width = dhash_width
        self.dhash_height = dhash_height
        self.block_rows = 4
        self.block_cols = 4


def _to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        return image
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def compute_phash_bits(image: np.ndarray, config: Optional[HashConfig] = None) -> np.ndarray:
    cfg = config or HashConfig()
    gray = _to_gray(image)
    resized = cv2.resize(gray, (cfg.phash_resize, cfg.phash_resize), interpolation=cv2.INTER_LINEAR)
    dct_src = np.float32(resized)
    dct_img = cv2.dct(dct_src)
    low = dct_img[: cfg.phash_lowfreq_size, : cfg.phash_lowfreq_size].copy()
    low[0, 0] = 0.0
    threshold = float(low.mean())
    return (low > threshold).astype(np.uint8).reshape(-1)


def compute_dhash_bits(image: np.ndarray, config: Optional[HashConfig] = None) -> np.ndarray:
    cfg = config or HashConfig()
    gray = _to_gray(image)
    resized = cv2.resize(gray, (cfg.dhash_width, cfg.dhash_height), interpolation=cv2.INTER_LINEAR)
    diff = resized[:, 1:] > resized[:, :-1]
    return diff.astype(np.uint8).reshape(-1)


def compute_block_hash_bits(image: np.ndarray, config: Optional[HashConfig] = None) -> np.ndarray:
    cfg = config or HashConfig()
    gray = _to_gray(image)
    h, w = gray.shape
    block_h = max(1, h // cfg.block_rows)
    block_w = max(1, w // cfg.block_cols)
    global_mean = float(gray.mean())
    bits = []
    for row in range(cfg.block_rows):
        for col in range(cfg.block_cols):
            y0 = row * block_h
            y1 = h if row == cfg.block_rows - 1 else (row + 1) * block_h
            x0 = col * block_w
            x1 = w if col == cfg.block_cols - 1 else (col + 1) * block_w
            block = gray[y0:y1, x0:x1]
            bits.append(1 if float(block.mean()) >= global_mean else 0)
    return np.asarray(bits, dtype=np.uint8)


def extract_all_features(image: np.ndarray, config: Optional[HashConfig] = None) -> Dict[str, np.ndarray]:
    cfg = config or HashConfig()
    phash = compute_phash_bits(image, cfg)
    dhash = compute_dhash_bits(image, cfg)
    block = compute_block_hash_bits(image, cfg)
    return {"phash": phash, "dhash": dhash, "block": block}
