"""algorithm_package 引擎内核公共导出入口。"""

from .comparator import (
    ParallelBuildConfig,
    build_doc_page_hashes,
    build_doc_page_hashes_with_meta,
    build_hashes_for_documents_parallel,
    compare_hashes,
    route_with_hashes,
    route_with_hashes_lsh,
)
from .feature_fusion import FusionConfig, ShardConfig
from .hash_layout import (
    FIXED_BLOCK_BITS,
    FIXED_PHASH_BITS,
    min_total_bits_for_split,
    resolve_fused_layout,
    split_total_bits,
)
from .image_preprocess import PreprocessConfig
from .multi_feature_hash import HashConfig
from .pdf_to_images import PdfRenderConfig, pdf_to_images
from .lsh_recall import (
    LshIndexDict,
    LshRecallConfig,
    ThreadSafeLshIndex,
    build_lsh_index,
    lsh_add_document,
    lsh_remove_document,
    lsh_upsert_document,
    pick_candidate_hashes_by_lsh_results,
    recall_candidates_by_lsh,
)

__all__ = [
    "FIXED_BLOCK_BITS",
    "FIXED_PHASH_BITS",
    "ParallelBuildConfig",
    "PdfRenderConfig",
    "pdf_to_images",
    "PreprocessConfig",
    "min_total_bits_for_split",
    "resolve_fused_layout",
    "split_total_bits",
    "HashConfig",
    "FusionConfig",
    "ShardConfig",
    "LshIndexDict",
    "LshRecallConfig",
    "ThreadSafeLshIndex",
    "build_doc_page_hashes",
    "build_doc_page_hashes_with_meta",
    "build_hashes_for_documents_parallel",
    "build_lsh_index",
    "lsh_add_document",
    "lsh_remove_document",
    "lsh_upsert_document",
    "recall_candidates_by_lsh",
    "pick_candidate_hashes_by_lsh_results",
    "compare_hashes",
    "route_with_hashes",
    "route_with_hashes_lsh",
]
