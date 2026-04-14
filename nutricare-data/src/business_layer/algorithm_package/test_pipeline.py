import argparse
import time
from functools import wraps
from pathlib import Path
from typing import List

from src.business_layer.algorithm_package.comparator import (
    ParallelBuildConfig,
    build_hashes_for_documents_parallel,
    route_with_hashes_lsh,
)
from src.business_layer.algorithm_package.feature_fusion import FusionConfig, ShardConfig
from src.business_layer.algorithm_package.image_preprocess import PreprocessConfig
from src.business_layer.algorithm_package.lsh_recall import LshRecallConfig, build_lsh_index
from src.business_layer.algorithm_package.multi_feature_hash import HashConfig
from src.business_layer.algorithm_package.pdf_to_images import PdfRenderConfig

# 仅测试脚本使用：本地可显式写死路径，业务流程请走参数传入
EXPLICIT_TEST_INPUTS: List[str] = [r"C:\Users\25158\Desktop\999"]


def timed(label: str):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            start_time = time.perf_counter()
            result = func(*args, **kwargs)
            elapsed = time.perf_counter() - start_time
            print("[TIMER] {0}: {1:.4f}s".format(label, elapsed))
            return result

        return wrapper

    return decorator


def run_once(pdf_paths: List[Path]) -> None:
    # 固定 fast 档参数
    render_cfg = PdfRenderConfig(dpi=150)
    prep_cfg = PreprocessConfig(
        target_width=288,
        target_height=288,
        deskew_trigger_degree=1.2,
        hough_threshold=140,
    )
    parallel_cfg = ParallelBuildConfig(
        max_doc_workers=6,
        max_page_workers_per_doc=2,
        max_docs_per_batch=6,
        max_inflight_pages=24,
        fail_fast=False,
    )
    print(
        "tier=fast | dpi={0} | prep={1}x{2} | deskew_trigger_deg={3} | parallel(doc={4},page/doc={5},batch={6},inflight={7})".format(
            render_cfg.dpi,
            prep_cfg.target_width,
            prep_cfg.target_height,
            prep_cfg.deskew_trigger_degree,
            parallel_cfg.max_doc_workers,
            parallel_cfg.max_page_workers_per_doc,
            parallel_cfg.max_docs_per_batch,
            parallel_cfg.max_inflight_pages,
        )
    )
    hash_cfg = HashConfig()
    fusion_cfg = FusionConfig()
    shard_cfg = ShardConfig(core_page_ratio=0.6, core_page_min=2, core_page_max=6)

    build_start = time.perf_counter()
    build_result = build_hashes_for_documents_parallel(
        pdf_paths=pdf_paths,
        render_cfg=render_cfg,
        prep_cfg=prep_cfg,
        hash_cfg=hash_cfg,
        parallel_cfg=parallel_cfg,
    )
    build_time_total = time.perf_counter() - build_start
    docs = {Path(k).name: v for k, v in build_result["hashes_map"].items()}
    skipped_docs = build_result["failed_docs"]
    stage_timings = build_result.get("timings", {})
    render_time_total = float(stage_timings.get("render_time_total", 0.0))
    preprocess_time_total = float(stage_timings.get("preprocess_time_total", 0.0))
    hash_extract_time_total = float(stage_timings.get("hash_extract_time_total", 0.0))

    valid_names = list(docs.keys())

    print("\n=== run_once tier=fast (LSH + sliding window) ===")
    print("build_hashes_parallel_time_total={0:.4f}s".format(build_time_total))
    print("pdf_render_time_total={0:.4f}s".format(render_time_total))
    print("preprocess_time_total={0:.4f}s".format(preprocess_time_total))
    print("hash_extract_time_total={0:.4f}s".format(hash_extract_time_total))
    print("file_count={0}".format(len(docs)))
    if skipped_docs:
        print("skipped_doc_count={0}".format(len(skipped_docs)))
        for item in skipped_docs:
            print("skipped_doc={0} | reason={1}".format(item["doc"], item["reason"]))
    for name, page_hashes in docs.items():
        print("doc={0}, pages={1}".format(name, len(page_hashes)))

    lsh_cfg = LshRecallConfig(
        phash_band_width=16,
        dhash_band_width=16,
        top_k=300,
        min_band_hits=2,
        use_core_pages=True,
    )
    lsh_index = build_lsh_index(docs, lsh_cfg)
    lsh_route_results = []
    lsh_route_time_total = 0.0
    for query_name in valid_names:
        route_start = time.perf_counter()
        route_result = route_with_hashes_lsh(
            query_hashes=docs[query_name],
            all_hashes_map=docs,
            fusion_cfg=fusion_cfg,
            shard_cfg=shard_cfg,
            hash_cfg=hash_cfg,
            lsh_cfg=lsh_cfg,
            lsh_index=lsh_index,
            query_id=query_name,
            exclude_doc_ids=[query_name],
        )
        lsh_route_time_total += time.perf_counter() - route_start
        lsh_route_results.append(route_result)
    lsh_route_results.sort(
        key=lambda x: x["similar_matches"][0]["distance"] if x["similar_matches"] else 1.0
    )
    print("lsh_route_time_total={0:.4f}s".format(lsh_route_time_total))
    for item in lsh_route_results:
        matches = item.get("similar_matches") or []
        if not matches:
            print("{0} | lsh_recall_count={1} | no_similar_under_threshold".format(item["query_pdf"], item["lsh_recall_count"]))
            continue
        names_dist = ", ".join(
            "{0}={1:.4f}".format(Path(m["doc_id"]).name, m["distance"]) for m in matches
        )
        print(
            "[LSH] {0} | target={1} | recall={2} | similar_count={3} | {4}".format(
                item["query_pdf"],
                item["target_bucket"],
                item["lsh_recall_count"],
                len(matches),
                names_dist,
            )
        )


def collect_pdf_paths(input_values: List[str]) -> List[Path]:
    paths = []
    for value in input_values:
        p = Path(value)
        if p.is_dir():
            paths.extend(sorted(p.glob("*.pdf")))
        elif p.is_file() and p.suffix.lower() == ".pdf":
            paths.append(p)
    dedup = []
    seen = set()
    for p in paths:
        k = str(p.resolve())
        if k not in seen:
            seen.add(k)
            dedup.append(p)
    return dedup


@timed("test_pipeline_main")
def main() -> None:
    parser = argparse.ArgumentParser(description="批量 PDF 相似度评估脚本")
    parser.add_argument("--inputs", nargs="+", required=False, help="PDF 文件路径或目录（可多个）")
    args = parser.parse_args()

    input_values = args.inputs if args.inputs else EXPLICIT_TEST_INPUTS
    pdf_paths = collect_pdf_paths(input_values)
    if len(pdf_paths) < 2:
        raise ValueError("至少提供 2 个 PDF 文件用于对比")

    run_once(pdf_paths)


if __name__ == "__main__":
    main()
