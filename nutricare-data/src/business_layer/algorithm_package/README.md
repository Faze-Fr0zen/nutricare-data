# PDF 相似度引擎（algorithm_package）

将 PDF 转为页级二值哈希，先 **LSH 粗召回**，再 **滑窗加权汉明精排**，输出是否相似与距离。本包只做计算，不绑定业务存储。

**依赖**：`pip install -r requirements.txt`（numpy、opencv-python、numba、pillow、pymupdf）

---

## 1. 页哈希长什么样（关键值从哪来）

单页一条融合向量，**顺序固定**为 `fuse_hash_bits`：

`phash || dhash || block`（`uint8` 的 0/1）

| 段 | 默认 bit 数 | 怎么算出来的 |
|----|----------------|--------------|
| pHash | **64** | `phash_lowfreq_size²`，默认 8×8 低频 DCT 二值化（常量见 `hash_layout.FIXED_PHASH_BITS`） |
| dHash | **默认 64** | `dhash_height × (dhash_width − 1)`，默认 9×8 灰度横向差分 |
| block | **16** | `block_rows × block_cols` 个 bit，默认 4×4，每块与全局均值比高低 |

**默认总长** = 64 + 64 + 16 = **144 bit**。常量集中在 `hash_layout.py`：`FIXED_PHASH_BITS`、`FIXED_BLOCK_BITS`（16）、`FIXED_BLOCK_ROWS/COLS`。

- **精排**（`compare_hashes` / `route_with_hashes`）：优先用你传入的 `HashConfig` 算各段长度；若未传，则用**第一条页哈希的 `size`**，并假定 phash=64、block=16、dHash=总长−80（见 `resolve_fused_layout`）。
- **LSH**（`build_lsh_index` / `recall_candidates_by_lsh`）：只拿到向量总长，用 **`split_total_bits`**：固定 phash 64 + block 16，其余全部算作 dHash 段，再按 `LshRecallConfig` 的 band 宽度切桶。

修改 `HashConfig` 改变任一段长度时，请同时检查 **精排** 与 **LSH band** 是否仍符合实验预期。

---

## 2. 距离与判定（精排）

对两页融合向量，在已知 `phash_len / dhash_len / block_len` 下算 **加权汉明**（block 位带中心/边缘权重），再对页对取平均得到 `window_distance`；文档级再加页数差惩罚、重复对齐惩罚：

`distance = window_distance + page_penalty + dup_penalty`

**是否相似**：`distance <= FusionConfig.strict_threshold`（默认 0.2）。

**多页对齐**：短文档在长文档上滑窗；查询页子集可由 `ShardConfig` 控制（动态核心页或全页，见下表）。

---

## 3. 配置项一览

### `PdfRenderConfig`（`pdf_to_images`）

| 字段 | 含义 | 默认 |
|------|------|------|
| `dpi` | 渲染 DPI | 150 |
| `dpi_min` | 允许的最小 dpi | 72 |
| `default_start_page` | 未指定 `start_page` 时从第几页起 | 1 |
| `skip_bad_pages` | 单页失败是否跳过 | True |
| `min_valid_pages` | 至少几页成功才通过 | 1 |
| `collect_page_errors` | 是否收集失败页信息 | True |
| `fallback_open_from_bytes` | 路径打开失败时是否再尝试整文件读入后以 stream 打开 | True |
| `try_repair_after_open` | 打开后是否调用 `Document.repair()`（需 PyMuPDF≥1.27；大文件较慢） | True |
| `collect_mupdf_warnings` | 是否在返回中附带 `mupdf_warnings`（MuPDF 内部告警文本） | True |

返回字典除 `images` 等外，可能含：`mupdf_warnings`（字符串列表）、`pdf_repaired_on_open`（打开时是否曾修复结构）。

**若控制台出现 `MuPDF error: syntax error: expected object number`**：多为 PDF xref/对象流不严格合规（扫描件、部分导出器）。可先 **升级 PyMuPDF**；仍报错时尝试用 Adobe「另存为」或命令行 `mutool clean 输入.pdf 输出.pdf` 再处理。本包已默认「内存流重试 + repair」，若仍失败则文件可能需离线修复。

### `PreprocessConfig`（`image_preprocess`）

| 字段 | 含义 | 默认 |
|------|------|------|
| `target_width` / `target_height` | 缩放目标边长 | 288 |
| `use_deskew` | 是否霍夫估计倾斜并旋转 | True |
| `deskew_trigger_degree` | 超过该角度才 deskew | 1.2 |
| `hough_threshold` 等 | Canny/Hough 线检测 | 见源码 |
| `num_workers` | `preprocess_batch` 线程数 | 4 |

当前默认参数即 fast 参数：`288x288`、`deskew_trigger_degree=1.2`、`hough_threshold=140`。

### `HashConfig`（`multi_feature_hash`）

| 字段 | 含义 | 默认 |
|------|------|------|
| `phash_resize` | pHash 前缩放边长 | 32 |
| `phash_lowfreq_size` | 低频块边长（bit 数为其平方） | 8（勿与布局常量混用名称） |
| `dhash_width` / `dhash_height` | dHash 输入尺寸 | 9 / 8 |
| `block_rows` / `block_cols` | 分块网格 | 4 / 4 |

### `FusionConfig`

`w_phash` / `w_dhash` / `w_block`、`center_weight` / `edge_weight`、`strict_threshold`（相似阈值）。

### `ShardConfig`

| 字段 | 含义 | 默认 |
|------|------|------|
| `core_page_ratio` / `core_page_min` / `core_page_max` | 动态核心页数量 | 0.6 / 2 / 6 |
| `use_all_pages` | 为 True 时不抽核心，全页参与 | False |
| `window_step` | 滑窗步长 | 1 |
| `page_count_penalty` / `dup_page_penalty` | 页数差、重复对齐惩罚系数 | 0.08 / 0.03 |

### `LshRecallConfig`

`phash_band_width` / `dhash_band_width`（各段内 band 宽）、`top_k`、`min_band_hits`、`use_core_pages`（查询侧是否用 `ShardConfig` 抽核心页）。

### `ParallelBuildConfig`（批量建哈希）

| 字段 | 含义 | 默认 |
|------|------|------|
| `max_doc_workers` | 文档级线程池大小 | 6 |
| `max_page_workers_per_doc` | 单文档内预处理线程数 | 2 |
| `max_docs_per_batch` | 每批提交的文档数 | 6 |
| `max_inflight_pages` | 全局「在飞」页数粗限 | **24** |
| `fail_fast` | 一单失败是否中止整批 | False |

### `LshIndexDict`

索引必含 **`buckets`** 与 **`doc_postings`**；删除文档只走倒排，不扫全库桶。持久化请成对保存。

---

## 4. 常用 API（怎么调）

| 用途 | 函数 |
|------|------|
| PDF → 图像与元数据 | `pdf_to_images(path, config=PdfRenderConfig())` → `images` / `failed_pages` 等 |
| 单 PDF → 页哈希列表 | `build_doc_page_hashes` / `build_doc_page_hashes_with_meta` |
| 多 PDF 并发建库 | `build_hashes_for_documents_parallel`；返回 `hashes_map` 的 key 为 **`str(路径)`** |
| 仅精排 | `compare_hashes`；多候选路由 | `route_with_hashes` |
| LSH 召回 + 精排 | `route_with_hashes_lsh`；可传入已有 `build_lsh_index` 结果 |
| 仅维护 LSH | `build_lsh_index`、`lsh_add_document`、`lsh_remove_document`、`lsh_upsert_document`、`ThreadSafeLshIndex` |
| 布局解析 | `hash_layout.split_total_bits`、`resolve_fused_layout`、常量 `FIXED_PHASH_BITS` 等 |

---

## 5. 示例

```python
from pathlib import Path

from src.business_layer.algorithm_package.comparator import (
    build_doc_page_hashes,
    route_with_hashes_lsh,
)
from src.business_layer.algorithm_package.feature_fusion import FusionConfig, ShardConfig
from src.business_layer.algorithm_package.image_preprocess import PreprocessConfig
from src.business_layer.algorithm_package.lsh_recall import LshRecallConfig, build_lsh_index
from src.business_layer.algorithm_package.multi_feature_hash import HashConfig
from src.business_layer.algorithm_package.pdf_to_images import PdfRenderConfig

render_cfg = PdfRenderConfig(dpi=200)
prep_cfg = PreprocessConfig()
hash_cfg = HashConfig()
fusion_cfg = FusionConfig()
shard_cfg = ShardConfig()
lsh_cfg = LshRecallConfig(top_k=300, min_band_hits=2)

# 单文档页哈希
page_hashes = build_doc_page_hashes(
    Path("a.pdf"),
    render_cfg=render_cfg,
    prep_cfg=prep_cfg,
    hash_cfg=hash_cfg,
)

# 全库 {doc_id: [页哈希, ...]} 由你方从 DB 加载；以下为演示
all_map = {"doc_a": page_hashes}
index = build_lsh_index(all_map, lsh_cfg)

query_hashes = build_doc_page_hashes(Path("query.pdf"), render_cfg=render_cfg, prep_cfg=prep_cfg, hash_cfg=hash_cfg)
out = route_with_hashes_lsh(
    query_hashes=query_hashes,
    all_hashes_map=all_map,
    fusion_cfg=fusion_cfg,
    shard_cfg=shard_cfg,
    hash_cfg=hash_cfg,
    lsh_cfg=lsh_cfg,
    lsh_index=index,
    query_id="query",
    exclude_doc_ids=[],
)
# out["target_bucket"] — "similar_pool" 或 "storage_pool"
# out["similar_matches"] — distance<=strict_threshold 的候选列表 [{"doc_id","distance"}, ...]，按 distance 升序
```

本地批量试跑（当前脚本固定 **fast** 参数）：`python -m src.business_layer.algorithm_package.test_pipeline --inputs "D:\pdfs"`
