from collections import defaultdict
from threading import RLock
from typing import Dict, List, Optional, Sequence, Tuple, TypedDict

import numpy as np

from .feature_fusion import ShardConfig, select_core_page_indices
from .hash_layout import split_total_bits


LshBucketKey = Tuple[str, bytes]
LshPosting = Tuple[str, int]
DocPostingEntry = Tuple[LshBucketKey, int]


class LshIndexDict(TypedDict):
    """LSH 索引结构：正排桶 + 文档倒排（删除仅走倒排，不扫描全桶）。"""

    buckets: Dict[LshBucketKey, List[LshPosting]]
    doc_postings: Dict[str, List[DocPostingEntry]]


class LshRecallConfig:
    def __init__(
        self,
        phash_band_width: int = 16,
        dhash_band_width: int = 16,
        top_k: int = 300,
        min_band_hits: int = 2,
        use_core_pages: bool = True,
    ) -> None:
        self.phash_band_width = phash_band_width
        self.dhash_band_width = dhash_band_width
        self.top_k = top_k
        self.min_band_hits = min_band_hits
        self.use_core_pages = use_core_pages


def _to_bucket_key(bits: np.ndarray) -> bytes:
    packed = np.packbits(bits.astype(np.uint8))
    return packed.tobytes()


def _split_page_into_bands(page_hash: np.ndarray, cfg: LshRecallConfig) -> List[Tuple[str, bytes]]:
    total_bits = int(page_hash.size)
    phash_len, dhash_len, block_len = split_total_bits(total_bits)

    p0 = 0
    p1 = phash_len
    d0 = p1
    d1 = d0 + dhash_len
    b0 = d1
    b1 = b0 + block_len

    bands: List[Tuple[str, bytes]] = []

    phash_width = max(1, int(cfg.phash_band_width))
    for i, start in enumerate(range(p0, p1, phash_width)):
        end = min(start + phash_width, p1)
        bands.append(("p{0}".format(i), _to_bucket_key(page_hash[start:end])))

    dhash_width = max(1, int(cfg.dhash_band_width))
    for i, start in enumerate(range(d0, d1, dhash_width)):
        end = min(start + dhash_width, d1)
        bands.append(("d{0}".format(i), _to_bucket_key(page_hash[start:end])))

    bands.append(("b0", _to_bucket_key(page_hash[b0:b1])))
    return bands


def _select_query_page_indices(
    query_hashes: Sequence[np.ndarray],
    lsh_cfg: LshRecallConfig,
    shard_cfg: Optional[ShardConfig],
) -> List[int]:
    page_count = len(query_hashes)
    if page_count == 0:
        return []
    if not lsh_cfg.use_core_pages:
        return list(range(page_count))
    return select_core_page_indices(page_count, shard_cfg)


def _append_bucket_posting(
    buckets: Dict[LshBucketKey, List[LshPosting]],
    doc_postings: Dict[str, List[DocPostingEntry]],
    doc_id: str,
    page_idx: int,
    band_id: str,
    band_key: bytes,
) -> None:
    bucket_key: LshBucketKey = (band_id, band_key)
    buckets.setdefault(bucket_key, []).append((doc_id, page_idx))
    doc_postings.setdefault(doc_id, []).append((bucket_key, page_idx))


def build_lsh_index(
    hashes_map: Dict[str, Sequence[np.ndarray]],
    lsh_cfg: Optional[LshRecallConfig] = None,
) -> LshIndexDict:
    cfg = lsh_cfg or LshRecallConfig()
    buckets: Dict[LshBucketKey, List[LshPosting]] = {}
    doc_postings: Dict[str, List[DocPostingEntry]] = defaultdict(list)
    for doc_id, page_hashes in hashes_map.items():
        for page_idx, page_hash in enumerate(page_hashes):
            for band_id, band_key in _split_page_into_bands(page_hash, cfg):
                _append_bucket_posting(buckets, doc_postings, doc_id, page_idx, band_id, band_key)
    return {"buckets": buckets, "doc_postings": dict(doc_postings)}


def lsh_add_document(
    lsh_index: LshIndexDict,
    doc_id: str,
    page_hashes: Sequence[np.ndarray],
    lsh_cfg: Optional[LshRecallConfig] = None,
) -> LshIndexDict:
    cfg = lsh_cfg or LshRecallConfig()
    buckets = lsh_index["buckets"]
    doc_postings = lsh_index["doc_postings"]
    for page_idx, page_hash in enumerate(page_hashes):
        for band_id, band_key in _split_page_into_bands(page_hash, cfg):
            _append_bucket_posting(buckets, doc_postings, doc_id, page_idx, band_id, band_key)
    return lsh_index


def lsh_remove_document(
    lsh_index: LshIndexDict,
    doc_id: str,
) -> LshIndexDict:
    inv = lsh_index["doc_postings"]
    entries = inv.pop(doc_id, None)
    if not entries:
        return lsh_index
    buckets = lsh_index["buckets"]
    for bucket_key, page_idx in entries:
        postings = buckets.get(bucket_key)
        if not postings:
            continue
        new_postings = [x for x in postings if not (x[0] == doc_id and x[1] == page_idx)]
        if new_postings:
            buckets[bucket_key] = new_postings
        else:
            buckets.pop(bucket_key, None)
    return lsh_index


def lsh_upsert_document(
    lsh_index: LshIndexDict,
    doc_id: str,
    page_hashes: Sequence[np.ndarray],
    lsh_cfg: Optional[LshRecallConfig] = None,
) -> LshIndexDict:
    lsh_remove_document(lsh_index, doc_id)
    return lsh_add_document(lsh_index, doc_id, page_hashes, lsh_cfg)


def recall_candidates_by_lsh(
    query_hashes: Sequence[np.ndarray],
    lsh_index: LshIndexDict,
    lsh_cfg: Optional[LshRecallConfig] = None,
    shard_cfg: Optional[ShardConfig] = None,
    exclude_doc_ids: Optional[Sequence[str]] = None,
) -> List[Dict[str, object]]:
    cfg = lsh_cfg or LshRecallConfig()
    buckets = lsh_index["buckets"]
    query_indices = _select_query_page_indices(query_hashes, cfg, shard_cfg)
    if not query_indices:
        return []

    exclude = set(exclude_doc_ids or [])
    score_map: Dict[str, int] = defaultdict(int)
    matched_pages: Dict[str, set] = defaultdict(set)

    for qidx in query_indices:
        page_hash = query_hashes[qidx]
        for band_id, band_key in _split_page_into_bands(page_hash, cfg):
            postings = buckets.get((band_id, band_key), [])
            for doc_id, page_idx in postings:
                if doc_id in exclude:
                    continue
                score_map[doc_id] += 1
                matched_pages[doc_id].add(page_idx)

    min_hits = max(1, int(cfg.min_band_hits))
    top_k = max(1, int(cfg.top_k))
    results: List[Dict[str, object]] = []
    for doc_id, score in score_map.items():
        if score < min_hits:
            continue
        results.append(
            {
                "doc_id": doc_id,
                "band_hits": score,
                "matched_page_count": len(matched_pages[doc_id]),
            }
        )

    results.sort(key=lambda x: (-int(x["band_hits"]), -int(x["matched_page_count"]), str(x["doc_id"])))
    return results[:top_k]


def pick_candidate_hashes_by_lsh_results(
    hashes_map: Dict[str, Sequence[np.ndarray]],
    lsh_results: Sequence[Dict[str, object]],
) -> Dict[str, Sequence[np.ndarray]]:
    candidate_map: Dict[str, Sequence[np.ndarray]] = {}
    for item in lsh_results:
        doc_id = str(item["doc_id"])
        if doc_id in hashes_map:
            candidate_map[doc_id] = hashes_map[doc_id]
    return candidate_map


class ThreadSafeLshIndex:
    def __init__(
        self,
        initial_index: Optional[LshIndexDict] = None,
        lsh_cfg: Optional[LshRecallConfig] = None,
    ) -> None:
        self._lock = RLock()
        self._cfg = lsh_cfg or LshRecallConfig()
        self._index: LshIndexDict = (
            initial_index if initial_index is not None else {"buckets": {}, "doc_postings": {}}
        )

    def snapshot(self) -> LshIndexDict:
        with self._lock:
            buckets = self._index["buckets"]
            inv = self._index["doc_postings"]
            return {
                "buckets": {k: list(v) for k, v in buckets.items()},
                "doc_postings": {k: list(v) for k, v in inv.items()},
            }

    def rebuild(self, hashes_map: Dict[str, Sequence[np.ndarray]]) -> None:
        with self._lock:
            self._index = build_lsh_index(hashes_map, self._cfg)

    def add_document(self, doc_id: str, page_hashes: Sequence[np.ndarray]) -> None:
        with self._lock:
            lsh_add_document(self._index, doc_id, page_hashes, self._cfg)

    def remove_document(self, doc_id: str) -> None:
        with self._lock:
            lsh_remove_document(self._index, doc_id)

    def upsert_document(self, doc_id: str, page_hashes: Sequence[np.ndarray]) -> None:
        with self._lock:
            lsh_upsert_document(self._index, doc_id, page_hashes, self._cfg)

    def recall(
        self,
        query_hashes: Sequence[np.ndarray],
        shard_cfg: Optional[ShardConfig] = None,
        exclude_doc_ids: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, object]]:
        with self._lock:
            return recall_candidates_by_lsh(
                query_hashes=query_hashes,
                lsh_index=self._index,
                lsh_cfg=self._cfg,
                shard_cfg=shard_cfg,
                exclude_doc_ids=exclude_doc_ids,
            )
