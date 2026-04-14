"""
文档数据指纹服务：集合中每条记录绑定文档元数据 ID（doc_metadata._id）与 khash（字符串数组）。
"""
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId

import config
from src.business_layer.algorithm_package.feature_fusion import FusionConfig
from src.constants import (
    CREATED_AT,
    DOC_ID,
    FINGERPRINT_DOCUMENT_ID,
    KEY_ABSOLUTE_PATH,
    KHASH,
    KHASH_COMPARATOR,
    RESPONSE_ID,
    UPDATED_AT,
)
from src.data_layer.mongodb import MongoRepository
from src.service.doc_metadata_service import DocMetadataService


class DocFingerprintService:
    """文档数据指纹的查询与写入。"""

    def __init__(self) -> None:
        collection = config.DOC_HASH_COLLECTION
        if not collection or not str(collection).strip():
            raise ValueError("配置 DOC_HASH_COLLECTION 不能为空")
        self._repo = MongoRepository(collection)
        meta_coll = getattr(config, "METADATA_COLLECTION", None)
        if not meta_coll or not str(meta_coll).strip():
            raise ValueError("配置 METADATA_COLLECTION 不能为空")
        self._metadata_repo = MongoRepository(str(meta_coll).strip())

    @staticmethod
    def total_distance_to_similarity_percent(
        total_distance: float,
        fusion_cfg: Optional[FusionConfig] = None,
    ) -> float:
        """
        将滑动窗口融合距离（compare_documents_by_sliding_window 的 total）映射为 0–100 的相似度，
        标尺与 FusionConfig.strict_threshold 一致：
        total 为 0 → 100%；约为 strict_threshold → 约 50%；约为 2×strict_threshold 及以上 → 0%（钳位）。
        """
        cfg = fusion_cfg or FusionConfig()
        t = float(cfg.strict_threshold)
        if t <= 0:
            t = 1e-9
        scale = 2.0 * t
        raw = 100.0 * (1.0 - float(total_distance) / scale)
        return float(max(0.0, min(100.0, raw)))

    @staticmethod
    def similar_matches_from_comparator(comparator: Any) -> list[dict[str, Any]]:
        """
        直接取自 doc_hash.khash_comparator 中的 similar_matches（route_with_hashes_lsh 写入），
        按条补充 similarity_percent；无字段或非法结构时返回空列表。
        """
        if not isinstance(comparator, dict):
            return []
        raw = comparator.get("similar_matches") or []
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            doc_id = str(item.get("doc_id") or "").strip()
            if not doc_id:
                continue
            dist = float(item.get("distance", 0.0))
            out.append(
                {
                    "doc_id": doc_id,
                    "similarity_percent": DocFingerprintService.total_distance_to_similarity_percent(
                        dist
                    ),
                }
            )
        return out

    def batch_get_khash_comparator_by_document_ids(
        self, document_ids: list[str]
    ) -> dict[str, Any]:
        """按元数据 id 列表批量读取 khash_comparator，返回 document_id -> 原始比较结果 dict。"""
        ids = [str(x).strip() for x in document_ids if str(x).strip()]
        if not ids:
            return {}
        out: dict[str, Any] = {}
        q = {FINGERPRINT_DOCUMENT_ID: {"$in": ids}}
        for row in self._repo.find(q):
            did = str(row.get(FINGERPRINT_DOCUMENT_ID) or "").strip()
            if did:
                out[did] = row.get(KHASH_COMPARATOR)
        return out

    @staticmethod
    def _parse_metadata_id(document_id: str) -> Optional[ObjectId]:
        if not document_id or not ObjectId.is_valid(document_id):
            return None
        return ObjectId(document_id)

    def create(self, document_id: str, khash: Any) -> dict:
        """
        新增或更新文档数据指纹：document_id 为 doc_metadata._id 的字符串形式。
        无记录则插入；已存在则更新 khash 与 updated_at。
        """
        oid = self._parse_metadata_id(document_id)
        if oid is None:
            raise ValueError("document_id 无效")
        doc_id_str = document_id.strip()
        kh = self._serialize_khash(khash)
        if not kh:
            raise ValueError("khash 不能为空")
        if self._metadata_repo.find_one({DOC_ID: oid}) is None:
            raise ValueError("文档元数据不存在")

        now = datetime.now(timezone.utc)
        existing = self._repo.find_one({FINGERPRINT_DOCUMENT_ID: doc_id_str})
        if existing is None:
            row: dict[str, Any] = {
                FINGERPRINT_DOCUMENT_ID: doc_id_str,
                KHASH: kh,
                CREATED_AT: now,
                UPDATED_AT: now,
            }
            ins = self._repo.insert_one(row)
            row[DOC_ID] = ins.inserted_id
            return self._serialize(row)

        self._repo.update_one(
            {FINGERPRINT_DOCUMENT_ID: doc_id_str},
            {"$set": {KHASH: kh, UPDATED_AT: now}},
        )
        doc = self._repo.find_one({FINGERPRINT_DOCUMENT_ID: doc_id_str})
        return self._serialize(doc) if doc else {}

    def persist_failure_as_empty_fingerprint(self, document_id: str) -> None:
        """
        强制落库“失败占位”：khash=[], khash_comparator.similar_matches=[]。

        设计目的：当文档处理多次失败且短期内无法得到有效指纹时，
        仍确保 doc_hash.khash_comparator 的结构可被前端/接口稳定读取。
        """
        doc_id_str = (document_id or "").strip()
        if not doc_id_str:
            raise ValueError("document_id 不能为空")

        now = datetime.now(timezone.utc)
        # 不走 create()：create() 会拒绝空 khash；这里允许空数组作为失败占位。
        self._repo.update_one(
            {FINGERPRINT_DOCUMENT_ID: doc_id_str},
            {
                "$setOnInsert": {FINGERPRINT_DOCUMENT_ID: doc_id_str, CREATED_AT: now},
                "$set": {
                    KHASH: [],
                    KHASH_COMPARATOR: {"similar_matches": []},
                    UPDATED_AT: now,
                },
            },
            upsert=True,
        )

    def find_one_metadata_without_fingerprint(self) -> Optional[dict]:
        """
        查询一条尚未具备有效数据指纹的文档元数据：
        无 doc_hash 记录，或对应记录的 khash 为空（缺省、空数组、空字符串）；
        且 absolute_path 必须存在、为字符串、trim 后非空（在聚合最前阶段即排除，
        避免无路径文档参与排序占位，从而阻塞后续有路径的待处理文档）。
        按创建时间升序取第一条；不存在则返回 None。
        """
        fp_coll = str(config.DOC_HASH_COLLECTION).strip()
        ap_field = f"${KEY_ABSOLUTE_PATH}"
        pipeline: list[dict[str, Any]] = [
            {
                "$match": {
                    KEY_ABSOLUTE_PATH: {"$exists": True, "$type": "string"},
                },
            },
            {
                "$addFields": {
                    "_ap_trim": {"$trim": {"input": ap_field}},
                },
            },
            {
                "$match": {
                    "$expr": {
                        "$gt": [{"$strLenCP": "$_ap_trim"}, 0],
                    },
                },
            },
            {
                "$lookup": {
                    "from": fp_coll,
                    "let": {"mid": {"$toString": f"${DOC_ID}"}},
                    "pipeline": [
                        {
                            "$match": {
                                "$expr": {
                                    "$eq": [
                                        f"${FINGERPRINT_DOCUMENT_ID}",
                                        "$$mid",
                                    ]
                                }
                            }
                        },
                    ],
                    "as": "_fp",
                }
            },
            {
                "$match": {
                    "$expr": {
                        "$or": [
                            {"$eq": [{"$size": "$_fp"}, 0]},
                            {
                                "$let": {
                                    "vars": {"k": {"$arrayElemAt": ["$_fp.khash", 0]}},
                                    "in": {
                                        "$or": [
                                            {"$eq": ["$$k", None]},
                                            {"$eq": ["$$k", ""]},
                                            {
                                                "$and": [
                                                    {"$isArray": "$$k"},
                                                    {"$eq": [{"$size": "$$k"}, 0]},
                                                ]
                                            },
                                        ]
                                    },
                                }
                            },
                        ]
                    }
                }
            },
            {"$sort": {CREATED_AT: 1}},
            {"$limit": 1},
            {"$project": {"_fp": 0, "_ap_trim": 0}},
        ]
        rows = list(self._metadata_repo.aggregate(pipeline))
        if not rows:
            return None
        return DocMetadataService._serialize(rows[0])

    def list_pending_doc_dedup_metadata(self) -> list[dict]:
        """
        供文档去重定时器使用：返回待入队元数据列表（当前每次最多 1 条，与原先单条入队一致）。
        无候选时返回空列表；由应用层定时回调写入「文档去重」队列。
        """
        meta = self.find_one_metadata_without_fingerprint()
        return [meta] if meta else []

    @staticmethod
    def _serialize_khash(raw: Any) -> list[str]:
        if raw is None:
            return []
        if isinstance(raw, str):
            s = raw.strip()
            return [s] if s else []
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()]
        return []

    @staticmethod
    def _serialize(doc: Optional[dict]) -> dict:
        if doc is None:
            return {}
        return {
            RESPONSE_ID: str(doc.get(DOC_ID, "")),
            FINGERPRINT_DOCUMENT_ID: doc.get(FINGERPRINT_DOCUMENT_ID),
            KHASH: DocFingerprintService._serialize_khash(doc.get(KHASH)),
            CREATED_AT: doc.get(CREATED_AT).isoformat() if doc.get(CREATED_AT) else None,
            UPDATED_AT: doc.get(UPDATED_AT).isoformat() if doc.get(UPDATED_AT) else None,
        }
