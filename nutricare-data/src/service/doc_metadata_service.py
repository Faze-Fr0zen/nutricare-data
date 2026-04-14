"""
文档元数据服务：唯一键为 storage_subdir + relative_path。
"""
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId

import config
from src.constants import (
    CATEGORY,
    CREATED_AT,
    DOC_ID,
    FINGERPRINT_DOCUMENT_ID,
    IS_DELETED,
    KEY_ABSOLUTE_PATH,
    KEY_METADATA,
    KEY_FILE_TYPE,
    KEY_RELATIVE_PATH,
    KEY_STORAGE_SUBDIR,
    KEY_TASK_ID,
    MD5,
    PROCESS_RESULT,
    RESPONSE_ID,
    SIZE,
    STATUS,
    TICKET_ID,
    TITLE,
    UPDATED_AT,
)
from src.data_layer.mongodb import MongoRepository

from .doc_handle_service import DocHandleService


class DocMetadataService:
    """文档元数据的增删改查。"""

    def __init__(self) -> None:
        collection = config.METADATA_COLLECTION
        if not collection or not str(collection).strip():
            raise ValueError("配置 METADATA_COLLECTION 不能为空")
        self._repo = MongoRepository(collection)

    def upsert(
        self,
        storage_subdir: str,
        relative_path: str,
        *,
        title: Optional[str] = None,
        ticket_id: Optional[str] = None,
        task_id: Optional[str] = None,
        absolute_path: Optional[str] = None,
        size: Optional[int] = None,
        md5: Optional[str] = None,
        file_type: Optional[str] = None,
        status: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> dict:
        """
        插入或更新一条文档元数据（按 storage_subdir + relative_path 定位）。
        """
        if not (storage_subdir or "").strip():
            raise ValueError("storage_subdir 不能为空")
        if not (relative_path or "").strip():
            raise ValueError("relative_path 不能为空")

        now = datetime.now(timezone.utc)
        filter_q = {
            KEY_STORAGE_SUBDIR: storage_subdir.strip(),
            KEY_RELATIVE_PATH: relative_path.strip(),
        }
        doc = self._repo.find_one(filter_q)

        set_fields: dict[str, Any] = {
            KEY_STORAGE_SUBDIR: storage_subdir.strip(),
            KEY_RELATIVE_PATH: relative_path.strip(),
            UPDATED_AT: now,
        }
        if title is not None:
            set_fields[TITLE] = title
        if ticket_id is not None:
            set_fields[TICKET_ID] = ticket_id
        if task_id is not None:
            set_fields[KEY_TASK_ID] = task_id
        if absolute_path is not None:
            set_fields[KEY_ABSOLUTE_PATH] = absolute_path
        if size is not None:
            set_fields[SIZE] = size
        if md5 is not None:
            set_fields[MD5] = md5
        if file_type is not None:
            set_fields[KEY_FILE_TYPE] = file_type
        if status is not None:
            set_fields[STATUS] = status
        if metadata is not None:
            set_fields[KEY_METADATA] = metadata

        if doc is None:
            set_fields[CREATED_AT] = now
            self._repo.update_one(filter_q, {"$set": set_fields}, upsert=True)
        else:
            self._repo.update_one(filter_q, {"$set": set_fields})

        result = self._repo.find_one(filter_q)
        return self._serialize(result) if result else {}

    def get_one(
        self,
        storage_subdir: str,
        relative_path: str,
    ) -> Optional[dict]:
        """
        根据 storage_subdir + relative_path 查询单条文档元数据。
        """
        if not (storage_subdir or "").strip() or not (relative_path or "").strip():
            return None
        doc = self._repo.find_one(
            {
                KEY_STORAGE_SUBDIR: storage_subdir.strip(),
                KEY_RELATIVE_PATH: relative_path.strip(),
            }
        )
        return self._serialize(doc) if doc else None

    def get_by_id(self, metadata_id: str) -> Optional[dict]:
        """
        根据元数据 id 查询单条文档元数据。
        """
        if not metadata_id or not ObjectId.is_valid(metadata_id):
            return None
        doc = self._repo.find_one({DOC_ID: ObjectId(metadata_id)})
        return self._serialize(doc) if doc else None

    def _metadata_by_ids(self, ids: list[str]) -> dict[str, dict]:
        oids = [ObjectId(i) for i in ids if ObjectId.is_valid(i)]
        if not oids:
            return {}
        out: dict[str, dict] = {}
        for doc in self._repo.find({DOC_ID: {"$in": oids}}):
            out[str(doc[DOC_ID])] = self._serialize(doc)
        return out

    def list_metadata(
        self,
        ticket_id: Optional[str] = None,
        task_id: Optional[str] = None,
        status: Optional[str] = None,
        storage_subdir: Optional[str] = None,
        skip: int = 0,
        limit: int = 20,
        *,
        process_result: Optional[str] = None,
        doc_handle_service: Optional[DocHandleService] = None,
        doc_fingerprint_service: Optional[Any] = None,
    ) -> tuple[int, list[dict]]:
        """
        查询文档元数据列表，支持按 ticket_id、task_id、status、storage_subdir 过滤与分页。
        process_result 非空时：仅保留「最新一条处理记录」的 process_result 等于该值的文档（与处理集合 $lookup 判定）。
        若传入 doc_handle_service，则在每条 row 上写入 latest_doc_handle（该文档最新处理记录，无则为 null）。
        若传入 doc_fingerprint_service，则在每条 row 上写入 similar_matches：来自 doc_hash.khash_comparator.similar_matches，
        每项在 doc_id、similarity_percent 基础上平铺对方元数据字段（无元数据时仅指纹字段；无指纹或无比对结果时为 []）。
        :return: (total, rows) 满足条件的总数与当前页行数据。
        """
        limit = min(limit, 100)
        base_match: dict[str, Any] = {}
        if ticket_id and str(ticket_id).strip():
            base_match[TICKET_ID] = ticket_id.strip()
        if task_id and str(task_id).strip():
            base_match[KEY_TASK_ID] = task_id.strip()
        if status and str(status).strip():
            base_match[STATUS] = status.strip()
        if storage_subdir and str(storage_subdir).strip():
            base_match[KEY_STORAGE_SUBDIR] = storage_subdir.strip()
        pr = process_result.strip() if process_result and str(process_result).strip() else None

        if pr is None:
            total = self._repo.collection.count_documents(base_match)
            cursor = (
                self._repo.find(base_match)
                .sort(UPDATED_AT, -1)
                .skip(skip)
                .limit(limit)
            )
            rows = [self._serialize(doc) for doc in cursor]
        else:
            proc_coll = (getattr(config, "DOC_PROCESSING_COLLECTION", None) or "").strip()
            if not proc_coll:
                raise ValueError("配置 DOC_PROCESSING_COLLECTION 不能为空")
            pipeline: list[dict[str, Any]] = [
                {"$match": base_match},
                {
                    "$lookup": {
                        "from": proc_coll,
                        "let": {
                            "sd": f"${KEY_STORAGE_SUBDIR}",
                            "rp": f"${KEY_RELATIVE_PATH}",
                        },
                        "pipeline": [
                            {
                                "$match": {
                                    "$expr": {
                                        "$and": [
                                            {
                                                "$eq": [
                                                    f"${KEY_STORAGE_SUBDIR}",
                                                    "$$sd",
                                                ]
                                            },
                                            {
                                                "$eq": [
                                                    f"${KEY_RELATIVE_PATH}",
                                                    "$$rp",
                                                ]
                                            },
                                        ]
                                    }
                                }
                            },
                            {"$sort": {UPDATED_AT: -1}},
                            {"$limit": 1},
                            {"$match": {PROCESS_RESULT: pr}},
                        ],
                        "as": "_latest_handle_filter",
                    }
                },
                {"$match": {"_latest_handle_filter.0": {"$exists": True}}},
                {
                    "$facet": {
                        "totals": [{"$count": "total"}],
                        "page": [
                            {"$sort": {UPDATED_AT: -1}},
                            {"$skip": skip},
                            {"$limit": limit},
                            {"$project": {"_latest_handle_filter": 0}},
                        ],
                    }
                },
            ]
            agg_out = list(self._repo.aggregate(pipeline))
            if not agg_out:
                total, rows = 0, []
            else:
                facet = agg_out[0]
                totals = facet.get("totals") or []
                total = int(totals[0].get("total", 0)) if totals else 0
                page_docs = facet.get("page") or []
                rows = [self._serialize(doc) for doc in page_docs]

        if doc_handle_service is not None:
            keys = [
                (
                    str(r.get(KEY_STORAGE_SUBDIR) or ""),
                    str(r.get(KEY_RELATIVE_PATH) or ""),
                )
                for r in rows
            ]
            latest_map = doc_handle_service.get_latest_by_doc_keys(keys)
            for r in rows:
                sk = str(r.get(KEY_STORAGE_SUBDIR) or "")
                rp = str(r.get(KEY_RELATIVE_PATH) or "")
                rec = latest_map.get((sk, rp))
                r["latest_doc_handle"] = rec if rec else None
        if doc_fingerprint_service is not None:
            from src.service.doc_fingerprint_service import DocFingerprintService

            mids = [str(r.get(RESPONSE_ID) or "").strip() for r in rows]
            mids = [m for m in mids if m]
            comp_map = doc_fingerprint_service.batch_get_khash_comparator_by_document_ids(
                mids
            )
            pairs: list[tuple[dict, list[dict[str, Any]]]] = []
            similar_ids: list[str] = []
            for r in rows:
                mid = str(r.get(RESPONSE_ID) or "").strip()
                comp = comp_map.get(mid)
                items = DocFingerprintService.similar_matches_from_comparator(comp)
                pairs.append((r, items))
                for it in items:
                    did = str(it.get("doc_id") or "").strip()
                    if did:
                        similar_ids.append(did)
            meta_map = self._metadata_by_ids(list(dict.fromkeys(similar_ids)))
            for r, items in pairs:
                r["similar_matches"] = [
                    {**it, **(meta_map.get(it["doc_id"]) or {})} for it in items
                ]
        return (total, rows)

    def delete_one(
        self,
        storage_subdir: str,
        relative_path: str,
    ) -> bool:
        """按 storage_subdir + relative_path 删除一条文档元数据。"""
        if not (storage_subdir or "").strip() or not (relative_path or "").strip():
            return False
        storage_subdir_val = storage_subdir.strip()
        relative_path_val = relative_path.strip()
        filter_q = {
            KEY_STORAGE_SUBDIR: storage_subdir_val,
            KEY_RELATIVE_PATH: relative_path_val,
        }

        # 先原子删除 doc_metadata，拿到被删记录的 _id，避免“元数据未删成功但子表已删”的竞态风险。
        deleted_meta = self._repo.collection.find_one_and_delete(filter_q)
        if not deleted_meta:
            return False

        metadata_oid = deleted_meta.get(DOC_ID)
        metadata_id_str = str(metadata_oid) if metadata_oid else ""
        if not metadata_id_str:
            # 正常情况下 metadata_oid 必须存在（因为 _id 就是主键），但这里兜底避免删错。
            return True

        # 级联删除：doc_processing / doc_hash
        doc_processing_repo = MongoRepository(config.DOC_PROCESSING_COLLECTION)
        doc_processing_repo.delete_many(filter_q)

        doc_hash_repo = MongoRepository(config.DOC_HASH_COLLECTION)
        doc_hash_repo.delete_many({FINGERPRINT_DOCUMENT_ID: metadata_id_str})

        return True

    def count_by_ticket(
        self,
        status: Optional[str] = None,
        storage_subdir: Optional[str] = None,
    ) -> dict:
        """
        以工单为单位统计文档数量。

        :param status: 可选，按状态过滤
        :param storage_subdir: 可选，按子目录过滤
        :return: {"total_count": int, "items": [{"ticket_id": str, "count": int}]}
        """
        match_query: dict[str, Any] = {
            TICKET_ID: {"$nin": [None, ""]},
        }
        if status and str(status).strip():
            match_query[STATUS] = status.strip()
        if storage_subdir and str(storage_subdir).strip():
            match_query[KEY_STORAGE_SUBDIR] = storage_subdir.strip()

        pipeline = [
            {"$match": match_query},
            {"$group": {"_id": f"${TICKET_ID}", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}},
        ]

        items = [
            {"ticket_id": doc.get("_id"), "count": doc.get("count", 0)}
            for doc in self._repo.aggregate(pipeline)
        ]
        total_count = sum(item["count"] for item in items)
        return {
            "total_count": total_count,
            "items": items,
        }

    def count_by_ticket_category(
        self,
        status: Optional[str] = None,
        storage_subdir: Optional[str] = None,
    ) -> dict[str, Any]:
        """
        按工单分类统计文档元数据条数（关联工单 category；文档需带 ticket_id）。
        用于展示「各分类下采集/下载的数据量」柱状图。

        :param status: 可选，按文档状态过滤
        :param storage_subdir: 可选，按存储子目录过滤
        :return: categories / counts 同序数组；total_count 为文档条数合计
        """
        tickets_coll = (getattr(config, "TICKETS_COLLECTION", None) or "").strip()
        if not tickets_coll:
            raise ValueError("配置 TICKETS_COLLECTION 不能为空")

        match_query: dict[str, Any] = {
            TICKET_ID: {"$nin": [None, ""]},
        }
        if status and str(status).strip():
            match_query[STATUS] = status.strip()
        if storage_subdir and str(storage_subdir).strip():
            match_query[KEY_STORAGE_SUBDIR] = storage_subdir.strip()

        pipeline: list[dict[str, Any]] = [
            {"$match": match_query},
            {
                "$lookup": {
                    "from": tickets_coll,
                    "let": {"tid": f"${TICKET_ID}"},
                    "pipeline": [
                        {
                            "$match": {
                                "$expr": {
                                    "$eq": [
                                        {"$toString": f"${DOC_ID}"},
                                        {"$toString": "$$tid"},
                                    ]
                                }
                            }
                        },
                        {"$match": {IS_DELETED: {"$ne": True}}},
                        {"$project": {CATEGORY: 1}},
                        {"$limit": 1},
                    ],
                    "as": "_ticket",
                }
            },
            {
                "$set": {
                    "_cat": {
                        "$cond": {
                            "if": {"$eq": [{"$size": "$_ticket"}, 0]},
                            "then": "未关联工单",
                            "else": {
                                "$let": {
                                    "vars": {
                                        "c": {"$arrayElemAt": [f"$_ticket.{CATEGORY}", 0]},
                                    },
                                    "in": {
                                        "$cond": {
                                            "if": {
                                                "$or": [
                                                    {"$eq": ["$$c", None]},
                                                    {"$eq": ["$$c", ""]},
                                                ]
                                            },
                                            "then": "未分类",
                                            "else": "$$c",
                                        }
                                    },
                                }
                            },
                        }
                    }
                }
            },
            {"$group": {"_id": "$_cat", "count": {"$sum": 1}}},
        ]

        merged: dict[str, int] = {}
        for row in self._repo.aggregate(pipeline):
            raw = row.get("_id") or "未分类"
            key = str(raw).strip() or "未分类"
            merged[key] = merged.get(key, 0) + int(row["count"])
        items = sorted(merged.items(), key=lambda x: (-x[1], x[0]))
        categories = [k for k, _ in items]
        counts = [v for _, v in items]
        return {
            "categories": categories,
            "counts": counts,
            "total_count": sum(counts),
        }

    @staticmethod
    def _serialize(doc: Optional[dict]) -> dict:
        """将 MongoDB 文档转为可序列化 dict。"""
        if doc is None:
            return {}
        return {
            RESPONSE_ID: str(doc.get(DOC_ID, "")),
            KEY_STORAGE_SUBDIR: doc.get(KEY_STORAGE_SUBDIR),
            KEY_RELATIVE_PATH: doc.get(KEY_RELATIVE_PATH),
            KEY_ABSOLUTE_PATH: doc.get(KEY_ABSOLUTE_PATH),
            TITLE: doc.get(TITLE),
            TICKET_ID: doc.get(TICKET_ID),
            KEY_TASK_ID: doc.get(KEY_TASK_ID),
            SIZE: doc.get(SIZE),
            MD5: doc.get(MD5),
            KEY_FILE_TYPE: doc.get(KEY_FILE_TYPE),
            STATUS: doc.get(STATUS),
            KEY_METADATA: doc.get(KEY_METADATA),
            CREATED_AT: doc.get(CREATED_AT).isoformat() if doc.get(CREATED_AT) else None,
            UPDATED_AT: doc.get(UPDATED_AT).isoformat() if doc.get(UPDATED_AT) else None,
        }
