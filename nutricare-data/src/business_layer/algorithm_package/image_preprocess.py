from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional

import cv2
import numpy as np


class PreprocessConfig:
    def __init__(
        self,
        target_width: int = 288,
        target_height: int = 288,
        gaussian_kernel: int = 3,
        gaussian_sigma: float = 0.0,
        use_gray: bool = True,
        use_deskew: bool = True,
        deskew_trigger_degree: float = 1.2,
        canny_low: int = 50,
        canny_high: int = 150,
        hough_threshold: int = 140,
        hough_min_line_length: int = 80,
        hough_max_line_gap: int = 10,
        max_skew_degree: float = 8.0,
        num_workers: int = 4,
    ) -> None:
        self.target_width = target_width
        self.target_height = target_height
        self.gaussian_kernel = gaussian_kernel
        self.gaussian_sigma = gaussian_sigma
        self.use_gray = use_gray
        self.use_deskew = use_deskew
        self.deskew_trigger_degree = deskew_trigger_degree
        self.canny_low = canny_low
        self.canny_high = canny_high
        self.hough_threshold = hough_threshold
        self.hough_min_line_length = hough_min_line_length
        self.hough_max_line_gap = hough_max_line_gap
        self.max_skew_degree = max_skew_degree
        self.num_workers = num_workers


def pil_or_ndarray_to_bgr(image_input):
    if isinstance(image_input, np.ndarray):
        if image_input.ndim == 2:
            return cv2.cvtColor(image_input, cv2.COLOR_GRAY2BGR)
        if image_input.ndim != 3:
            raise ValueError("Unsupported ndarray image ndim: {0}".format(image_input.ndim))
        channels = image_input.shape[2]
        if channels == 3:
            return image_input
        if channels == 4:
            return cv2.cvtColor(image_input, cv2.COLOR_BGRA2BGR)
        raise ValueError("Unsupported ndarray channel count: {0}".format(channels))
    rgb = np.asarray(image_input)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _ensure_odd(value: int) -> int:
    return value if value % 2 == 1 else value + 1


def estimate_skew_angle(gray: np.ndarray, cfg: PreprocessConfig) -> float:
    edges = cv2.Canny(gray, cfg.canny_low, cfg.canny_high)
    lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=np.pi / 180.0,
        threshold=cfg.hough_threshold,
        minLineLength=cfg.hough_min_line_length,
        maxLineGap=cfg.hough_max_line_gap,
    )
    if lines is None:
        return 0.0

    angles = []
    for line in lines:
        x1, y1, x2, y2 = line[0]
        angle = np.degrees(np.arctan2(y2 - y1, x2 - x1))
        if abs(angle) <= cfg.max_skew_degree:
            angles.append(angle)
    if not angles:
        return 0.0
    return float(np.median(np.array(angles, dtype=np.float32)))


def rotate_keep_size(gray: np.ndarray, angle: float) -> np.ndarray:
    h, w = gray.shape[:2]
    center = (w / 2.0, h / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(
        gray,
        matrix,
        (w, h),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )


def preprocess_image(image_input, config: Optional[PreprocessConfig] = None) -> np.ndarray:
    cfg = config or PreprocessConfig()
    bgr = pil_or_ndarray_to_bgr(image_input)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if cfg.use_gray else bgr
    if cfg.use_deskew and isinstance(gray, np.ndarray) and gray.ndim == 2:
        angle = estimate_skew_angle(gray, cfg)
        # 仅当倾斜角超过触发阈值时才执行 deskew，避免微小噪声抖动导致不必要旋转
        if abs(angle) >= max(0.0, cfg.deskew_trigger_degree):
            gray = rotate_keep_size(gray, -angle)
    resized = cv2.resize(gray, (cfg.target_width, cfg.target_height), interpolation=cv2.INTER_LINEAR)
    kernel = _ensure_odd(cfg.gaussian_kernel)
    return cv2.GaussianBlur(resized, (kernel, kernel), cfg.gaussian_sigma)


def preprocess_batch(images: List, config: Optional[PreprocessConfig] = None) -> List[np.ndarray]:
    cfg = config or PreprocessConfig()
    worker_count = max(1, cfg.num_workers)
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        return list(executor.map(lambda img: preprocess_image(img, cfg), images))
