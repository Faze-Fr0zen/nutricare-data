"""文档去重通道：向「文档去重」主题入队 / 消费，建页哈希并调用 route_with_hashes_lsh。"""

import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

import config
from src.business_layer.algorithm_package.comparator import (
    build_doc_page_hashes,
    route_with_hashes_lsh,
)
from src.business_layer.task_queue import get_task_queue
from src.constants import (
    KHASH_COMPARATOR,
    FINGERPRINT_DOCUMENT_ID,
    KHASH,
    KEY_ABSOLUTE_PATH,
    RESPONSE_ID,
    TASK_QUEUE_TOPIC_DOC_DEDUP,
    UPDATED_AT,
)
from src.data_layer.mongodb import MongoRepository
from src.service.doc_fingerprint_service import DocFingerprintService

logger = logging.getLogger(__name__)

# 全局单例（懒加载，线程安全）
_instance: Optional["InvokingKhash"] = None
_instance_lock = threading.Lock()

# 落库的 similar_matches 数量上限。
# 避免similar_matches 结构过大拖慢 Mongo 写入/读取。
MAX_PERSISTED_SIMILAR_MATCHES = 10


def get_invoking_khash() -> "InvokingKhash":
    """获取 InvokingKhash 的全局唯一实例。"""
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = InvokingKhash()
    return _instance


class InvokingKhash:
    """文档去重队列与 khash / LSH 路由编排；通过 get_invoking_khash() 获取单例。"""

    def __init__(self) -> None:
        self._consumer_stop_event = threading.Event()
        self._consumer_thread: Optional[threading.Thread] = None
        # 内存变量：记录每条文档（metadata_id）处理失败次数；
        self._dedup_fail_counts: Dict[str, int] = {}
        self._dedup_fail_counts_lock = threading.Lock()

    @staticmethod
    def _shrink_route_result_for_persistence(route_result: Dict[str, Any]) -> Dict[str, Any]:
        """
        只保留前端/后续查询真正需要的 khash_comparator 字段，避免落库时把大字段（all_results/detail）写进去。
        当前系统只使用 similar_matches（doc_id + distance）来渲染“相似文档”列表。
        """
        raw_similar = route_result.get("similar_matches") or []
        if not isinstance(raw_similar, list):
            raw_similar = []

        cleaned: List[Dict[str, Any]] = []
        for item in raw_similar:
            if not isinstance(item, dict):
                continue
            doc_id = str(item.get("doc_id") or "").strip()
            if not doc_id:
                continue
            try:
                dist = float(item.get("distance", 0.0))
            except (TypeError, ValueError):
                dist = 0.0
            cleaned.append({"doc_id": doc_id, "distance": dist})

        # 按 distance 升序排序：距离越小越相似，确保截断后的前 N 也是“最相似”的。
        cleaned.sort(key=lambda x: (float(x.get("distance", 0.0)), str(x.get("doc_id", ""))))
        cleaned = cleaned[:MAX_PERSISTED_SIMILAR_MATCHES]
        return {
            # DocFingerprintService.similar_matches_from_comparator 直接读取该字段
            "similar_matches": cleaned,
        }

    def start_doc_dedup_consumer(self) -> None:
        """启动「文档去重」队列消费者线程（重复启动会忽略）。"""
        if self._consumer_thread is not None and self._consumer_thread.is_alive():
            return
        self._consumer_stop_event.clear()
        self._consumer_thread = threading.Thread(
            target=self._doc_dedup_consume_loop,
            name="doc-dedup-queue-consumer",
            daemon=True,
        )
        self._consumer_thread.start()
        logger.info("文档去重队列消费者已启动")

    def stop_doc_dedup_consumer(self) -> None:
        """停止「文档去重」队列消费者线程。"""
        self._consumer_stop_event.set()
        if self._consumer_thread is not None:
            self._consumer_thread.join(timeout=5)
            self._consumer_thread = None
        logger.info("文档去重队列消费者已停止")

    def _doc_dedup_consume_loop(self) -> None:
        while not self._consumer_stop_event.is_set():
            metadata_id = ""
            try:
                task = self.poll_doc_dedup_task(timeout=1.0)
                if task is None:
                    continue
                metadata_id = str((task or {}).get(RESPONSE_ID) or "").strip()
                self.route_lsh_for_metadata_task(task)
                if metadata_id:
                    with self._dedup_fail_counts_lock:
                        self._dedup_fail_counts.pop(metadata_id, None)
                logger.info(
                    "文档去重  完成 metadata_id=%s",
                    metadata_id,
                )
            except Exception:
                # 若能取到 metadata_id，则累计失败次数：达到 3 次写入空占位。
                if metadata_id:
                    should_persist_empty = False
                    with self._dedup_fail_counts_lock:
                        next_cnt = self._dedup_fail_counts.get(metadata_id, 0) + 1
                        self._dedup_fail_counts[metadata_id] = next_cnt
                        should_persist_empty = next_cnt == 3
                    if should_persist_empty:
                        try:
                            DocFingerprintService().persist_failure_as_empty_fingerprint(metadata_id)
                        except Exception:
                            logger.exception(
                                "文档去重失败占位落库失败 metadata_id=%s",
                                metadata_id,
                            )
                        finally:
                            # 强制落库后，避免该 metadata_id 在内存中继续累计失败次数。
                            with self._dedup_fail_counts_lock:
                                self._dedup_fail_counts.pop(metadata_id, None)
                logger.exception("文档去重消费失败")
                continue

    @staticmethod
    def _decode_khash_page(s: str) -> np.ndarray:
        t = (s or "").strip()
        if not t:
            raise ValueError("empty khash page")
        if not set(t) <= {"0", "1"}:
            raise ValueError("khash page must be 0/1 bitstring")
        return np.asarray([1 if c == "1" else 0 for c in t], dtype=np.uint8)

    @staticmethod
    def _page_hashes_to_khash_strings(page_hashes: Sequence[np.ndarray]) -> List[str]:
        out: List[str] = []
        for h in page_hashes:
            flat = np.asarray(h, dtype=np.uint8).ravel()
            out.append("".join("1" if int(x) else "0" for x in flat))
        return out

    @staticmethod
    def _to_bson_value(obj: Any) -> Any:
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        if isinstance(obj, (np.floating, np.integer)):
            return float(obj) if isinstance(obj, np.floating) else int(obj)
        if isinstance(obj, dict):
            return {str(k): InvokingKhash._to_bson_value(v) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [InvokingKhash._to_bson_value(x) for x in obj]
        return obj

    def put_doc_dedup_task(self, task: dict) -> int:
        """
        向「文档去重」主题入队一条任务（文档元数据字典，须含 RESPONSE_ID）。
        与同主题已入队且 id 相同的任务会去重；缺 id 则不入队。
        返回实际入队数量（0 或 1）。
        """
        return get_task_queue().put_many([task], topic=TASK_QUEUE_TOPIC_DOC_DEDUP)

    def poll_doc_dedup_task(self, timeout: float = 1.0) -> Optional[dict]:
        """从「文档去重」主题阻塞取一条任务（文档元数据序列化字典）。"""
        return get_task_queue().get(topic=TASK_QUEUE_TOPIC_DOC_DEDUP, timeout=timeout)

    def load_fingerprint_hashes_map(
        self,
        *,
        exclude_document_id: Optional[str] = None,
    ) -> Dict[str, List[np.ndarray]]:
        """从 doc_hash 集合加载已有有效 khash，得到 {document_id: [页哈希, ...]}。"""
        coll = getattr(config, "DOC_HASH_COLLECTION", None)
        if not coll or not str(coll).strip():
            return {}
        repo = MongoRepository(str(coll).strip())
        out: Dict[str, List[np.ndarray]] = {}
        ex = (exclude_document_id or "").strip()
        for row in repo.find({FINGERPRINT_DOCUMENT_ID: {"$exists": True, "$ne": ""}}):
            did = str(row.get(FINGERPRINT_DOCUMENT_ID) or "").strip()
            if not did or (ex and did == ex):
                continue
            raw_k = row.get(KHASH)
            if not isinstance(raw_k, list) or not raw_k:
                continue
            pages: List[np.ndarray] = []
            bad = False
            for item in raw_k:
                if item is None:
                    bad = True
                    break
                try:
                    pages.append(self._decode_khash_page(str(item)))
                except ValueError:
                    bad = True
                    break
            if not bad and pages:
                out[did] = pages
        return out

    def _persist_fingerprint_and_lsh_route(
        self,
        metadata_id: str,
        khash_strings: List[str],
        route_result: Dict[str, Any],
    ) -> None:
        """将 khash 与 LSH 路由结果写入 DOC_HASH_COLLECTION（同一条 document_id 记录）。"""
        DocFingerprintService().create(metadata_id, khash_strings)
        coll = getattr(config, "DOC_HASH_COLLECTION", None)
        if not coll or not str(coll).strip():
            return
        now = datetime.now(timezone.utc)
        to_store = self._shrink_route_result_for_persistence(route_result)
        MongoRepository(str(coll).strip()).update_one(
            {FINGERPRINT_DOCUMENT_ID: metadata_id},
            {
                "$set": {
                    KHASH_COMPARATOR: self._to_bson_value(to_store),
                    UPDATED_AT: now,
                }
            },
        )

    def route_lsh_for_metadata_task(self, task: dict) -> Dict[str, Any]:
        """
        对队列中的一条文档元数据：从磁盘 PDF 建查询哈希，与库内已有指纹做 LSH 召回并精排；
        将 khash 与路由结果写入 DOC_HASH_COLLECTION。元数据 id 取自任务的 RESPONSE_ID。
        """
        mid = str((task or {}).get(RESPONSE_ID) or "").strip()
        if not mid:
            raise ValueError("任务缺少元数据 id")
        path_raw = task.get(KEY_ABSOLUTE_PATH)
        path = Path(str(path_raw or "").strip())
        if not path_raw or not path.is_file():
            raise ValueError("任务缺少有效 absolute_path 或文件不存在")

        query_hashes = build_doc_page_hashes(path)
        khash_strings = self._page_hashes_to_khash_strings(query_hashes)
        all_hashes_map = self.load_fingerprint_hashes_map(exclude_document_id=mid)
        route_result = route_with_hashes_lsh(
            query_hashes=query_hashes,
            all_hashes_map=all_hashes_map,
            query_id=mid,
            exclude_doc_ids=[mid],
        )

        self._persist_fingerprint_and_lsh_route(mid, khash_strings, route_result)

        return route_result
