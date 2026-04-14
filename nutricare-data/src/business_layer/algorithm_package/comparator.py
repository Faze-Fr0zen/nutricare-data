from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import BoundedSemaphore
from typing import Dict, List, Optional, Sequence

import numpy as np

from .feature_fusion import (
    FusionConfig,
    ShardConfig,
    compare_documents_by_sliding_window,
    fuse_hash_bits,
    is_recall_match,
)
from .image_preprocess import PreprocessConfig, preprocess_batch
from .lsh_recall import (
    LshIndexDict,
    LshRecallConfig,
    build_lsh_index,
    pick_candidate_hashes_by_lsh_results,
    recall_candidates_by_lsh,
)
from .multi_feature_hash import HashConfig, extract_all_features
from .pdf_to_images import PdfRenderConfig, pdf_to_images


class ParallelBuildConfig:
    def __init__(
        self,
        max_doc_workers: int = 6,
        max_page_workers_per_doc: int = 2,
        max_docs_per_batch: int = 6,
        max_inflight_pages: int = 24,
        fail_fast: bool = False,
    ) -> None:
        # 文档级并发：同一时刻并行处理多少个 PDF
        self.max_doc_workers = max_doc_workers
        # 文档内并发：单文档内部页预处理并发，建议小并发避免峰值内存和线程安全风险
        self.max_page_workers_per_doc = max_page_workers_per_doc
        # 批次限制：进一步抑制内存峰值，分批提交文档任务
        self.max_docs_per_batch = max_docs_per_batch
        # 全局页并发令牌：粗粒度限制“同时在处理的页量”（略提高默认以改善吞吐，可按内存调低）
        self.max_inflight_pages = max_inflight_pages
        self.fail_fast = fail_fast


def _clone_preprocess_config(base: Optional[PreprocessConfig], page_workers: int) -> PreprocessConfig:
    cfg = base or PreprocessConfig()
    return PreprocessConfig(
        target_width=cfg.target_width,
        target_height=cfg.target_height,
        gaussian_kernel=cfg.gaussian_kernel,
        gaussian_sigma=cfg.gaussian_sigma,
        use_gray=cfg.use_gray,
        use_deskew=cfg.use_deskew,
        deskew_trigger_degree=cfg.deskew_trigger_degree,
        canny_low=cfg.canny_low,
        canny_high=cfg.canny_high,
        hough_threshold=cfg.hough_threshold,
        hough_min_line_length=cfg.hough_min_line_length,
        hough_max_line_gap=cfg.hough_max_line_gap,
        max_skew_degree=cfg.max_skew_degree,
        num_workers=max(1, page_workers),
    )

def _build_single_doc_hashes(
    pdf_path: Path,
    render_cfg: PdfRenderConfig,
    prep_cfg: PreprocessConfig,
    hash_cfg: HashConfig,
) -> Dict[str, object]:
    # Use perf_counter for stable wall-clock stage timings.
    import time

    t0 = time.perf_counter()
    render_result = pdf_to_images(pdf_path, config=render_cfg)
    render_elapsed = time.perf_counter() - t0

    pil_pages = render_result["images"]

    t1 = time.perf_counter()
    preprocessed_pages = preprocess_batch(pil_pages, prep_cfg)
    preprocess_elapsed = time.perf_counter() - t1

    page_hashes = []
    t2 = time.perf_counter()
    for page in preprocessed_pages:
        features = extract_all_features(page, hash_cfg)
        page_hashes.append(fuse_hash_bits(features))
    hash_extract_elapsed = time.perf_counter() - t2

    return {
        "page_hashes": page_hashes,
        "failed_pages": render_result["failed_pages"],
        "valid_page_count": render_result["valid_page_count"],
        "requested_page_count": render_result["requested_page_count"],
        "timings": {
            "render_time": render_elapsed,
            "preprocess_time": preprocess_elapsed,
            "hash_extract_time": hash_extract_elapsed,
        },
    }


def build_doc_page_hashes(
    pdf_path: Path,
    render_cfg: Optional[PdfRenderConfig] = None,
    prep_cfg: Optional[PreprocessConfig] = None,
    hash_cfg: Optional[HashConfig] = None,
) -> List[np.ndarray]:
    result = build_doc_page_hashes_with_meta(pdf_path, render_cfg, prep_cfg, hash_cfg)
    return result["page_hashes"]


def build_doc_page_hashes_with_meta(
    pdf_path: Path,
    render_cfg: Optional[PdfRenderConfig] = None,
    prep_cfg: Optional[PreprocessConfig] = None,
    hash_cfg: Optional[HashConfig] = None,
) -> Dict[str, object]:
    rcfg = render_cfg or PdfRenderConfig()
    pcfg = prep_cfg or PreprocessConfig()
    hcfg = hash_cfg or HashConfig()
    return _build_single_doc_hashes(pdf_path, rcfg, pcfg, hcfg)


def build_hashes_for_documents_parallel(
    pdf_paths: Sequence[Path],
    render_cfg: Optional[PdfRenderConfig] = None,
    prep_cfg: Optional[PreprocessConfig] = None,
    hash_cfg: Optional[HashConfig] = None,
    parallel_cfg: Optional[ParallelBuildConfig] = None,
) -> Dict[str, object]:
    rcfg = render_cfg or PdfRenderConfig()
    hcfg = hash_cfg or HashConfig()
    pcfg_base = prep_cfg or PreprocessConfig()
    parallel = parallel_cfg or ParallelBuildConfig()

    if not pdf_paths:
        return {
            "hashes_map": {},
            "failed_docs": [],
            "timings": {"render_time_total": 0.0, "preprocess_time_total": 0.0, "hash_extract_time_total": 0.0},
        }

    max_doc_workers = max(1, parallel.max_doc_workers)
    max_docs_per_batch = max(1, parallel.max_docs_per_batch)
    page_tokens = max(1, parallel.max_inflight_pages)
    page_semaphore = BoundedSemaphore(page_tokens)

    hashes_map = {}
    failed_docs = []
    render_time_total = 0.0
    preprocess_time_total = 0.0
    hash_extract_time_total = 0.0

    def worker(path: Path):
        # Fixed small token quota prevents a single large PDF from monopolizing all tokens.
        token_need = min(page_tokens, max(1, parallel.max_page_workers_per_doc))
        for _ in range(token_need):
            page_semaphore.acquire()
        try:
            # 文档内部使用小并发，降低 MuPDF/内存风险
            local_pcfg = _clone_preprocess_config(pcfg_base, parallel.max_page_workers_per_doc)
            return _build_single_doc_hashes(path, rcfg, local_pcfg, hcfg)
        finally:
            for _ in range(token_need):
                page_semaphore.release()

    for batch_start in range(0, len(pdf_paths), max_docs_per_batch):
        batch = pdf_paths[batch_start : batch_start + max_docs_per_batch]
        with ThreadPoolExecutor(max_workers=max_doc_workers) as executor:
            futures = {executor.submit(worker, Path(p)): str(p) for p in batch}
            for future in as_completed(futures):
                doc_id = futures[future]
                try:
                    meta = future.result()
                    hashes_map[doc_id] = meta["page_hashes"]
                    timings = meta.get("timings", {})
                    render_time_total += float(timings.get("render_time", 0.0))
                    preprocess_time_total += float(timings.get("preprocess_time", 0.0))
                    hash_extract_time_total += float(timings.get("hash_extract_time", 0.0))
                except Exception as exc:
                    failed_docs.append({"doc": doc_id, "reason": str(exc)})
                    if parallel.fail_fast:
                        raise

    return {
        "hashes_map": hashes_map,
        "failed_docs": failed_docs,
        "timings": {
            "render_time_total": render_time_total,
            "preprocess_time_total": preprocess_time_total,
            "hash_extract_time_total": hash_extract_time_total,
        },
    }


def compare_hashes(
    query_hashes: Sequence[np.ndarray],
    candidate_hashes: Sequence[np.ndarray],
    fusion_cfg: Optional[FusionConfig] = None,
    shard_cfg: Optional[ShardConfig] = None,
    hash_cfg: Optional[HashConfig] = None,
    query_id: str = "",
    candidate_id: str = "",
) -> Dict[str, object]:
    fcfg = fusion_cfg or FusionConfig()
    distance, detail = compare_documents_by_sliding_window(
        query_hashes, candidate_hashes, fcfg, shard_cfg, hash_cfg=hash_cfg
    )
    return {
        "query_pdf": query_id,
        "candidate_pdf": candidate_id,
        "query_pages": len(query_hashes),
        "candidate_pages": len(candidate_hashes),
        "distance": distance,
        "is_similar": is_recall_match(distance, fcfg),
        "detail": detail,
    }


def route_with_hashes(
    query_hashes: Sequence[np.ndarray],
    candidate_hashes_map: Dict[str, Sequence[np.ndarray]],
    fusion_cfg: Optional[FusionConfig] = None,
    shard_cfg: Optional[ShardConfig] = None,
    hash_cfg: Optional[HashConfig] = None,
    query_id: str = "",
) -> Dict[str, object]:
    if not candidate_hashes_map:
        return {
            "query_pdf": query_id,
            "target_bucket": "storage_pool",
            "similar_matches": [],
            "all_results": [],
        }

    fcfg = fusion_cfg or FusionConfig()
    results = []
    for candidate_id, candidate_hashes in candidate_hashes_map.items():
        results.append(
            compare_hashes(
                query_hashes=query_hashes,
                candidate_hashes=candidate_hashes,
                fusion_cfg=fcfg,
                shard_cfg=shard_cfg,
                hash_cfg=hash_cfg,
                query_id=query_id,
                candidate_id=candidate_id,
            )
        )
    similar_matches = [
        {"doc_id": str(r["candidate_pdf"]), "distance": float(r["distance"])}
        for r in results
        if is_recall_match(float(r["distance"]), fcfg)
    ]
    similar_matches.sort(key=lambda x: (x["distance"], str(x["doc_id"])))
    target_bucket = "similar_pool" if similar_matches else "storage_pool"
    return {
        "query_pdf": query_id,
        "target_bucket": target_bucket,
        "similar_matches": similar_matches,
        "all_results": results,
    }


def route_with_hashes_lsh(
    query_hashes: Sequence[np.ndarray],
    all_hashes_map: Dict[str, Sequence[np.ndarray]],
    fusion_cfg: Optional[FusionConfig] = None,
    shard_cfg: Optional[ShardConfig] = None,
    hash_cfg: Optional[HashConfig] = None,
    lsh_cfg: Optional[LshRecallConfig] = None,
    lsh_index: Optional[LshIndexDict] = None,
    query_id: str = "",
    exclude_doc_ids: Optional[Sequence[str]] = None,
) -> Dict[str, object]:
    cfg = lsh_cfg or LshRecallConfig()
    index = lsh_index or build_lsh_index(all_hashes_map, cfg)
    lsh_results = recall_candidates_by_lsh(
        query_hashes=query_hashes,
        lsh_index=index,
        lsh_cfg=cfg,
        shard_cfg=shard_cfg,
        exclude_doc_ids=exclude_doc_ids,
    )
    candidate_hashes_map = pick_candidate_hashes_by_lsh_results(all_hashes_map, lsh_results)
    route_result = route_with_hashes(
        query_hashes=query_hashes,
        candidate_hashes_map=candidate_hashes_map,
        fusion_cfg=fusion_cfg,
        shard_cfg=shard_cfg,
        hash_cfg=hash_cfg,
        query_id=query_id,
    )
    return route_result
