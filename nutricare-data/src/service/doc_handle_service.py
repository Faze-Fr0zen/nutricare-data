"""
文档处理记录服务：写入「文档处理」集合，关联工单与文档（storage_subdir + relative_path）。
"""
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId

import config
from src.constants import (
    CREATED_AT,
    DOC_ID,
    KEY_RELATIVE_PATH,
    KEY_STORAGE_SUBDIR,
    PROCESS_DESCRIPTION,
    PROCESS_RESULT,
    PROCESSOR_CODE,
    PROCESSOR_NAME,
    RESPONSE_ID,
    TICKET_ID,
    UPDATED_AT,
)
from src.data_layer.mongodb import MongoRepository


class DocHandleService:
    """文档处理记录的增查。"""

    def __init__(self) -> None:
        collection = config.DOC_PROCESSING_COLLECTION
        if not collection or not str(collection).strip():
            raise ValueError("配置 DOC_PROCESSING_COLLECTION 不能为空")
        self._repo = MongoRepository(collection)

    @staticmethod
    def _parse_id(record_id: str) -> Optional[ObjectId]:
        return ObjectId(record_id) if record_id and ObjectId.is_valid(record_id) else None

    def create(
        self,
        ticket_id: Optional[str],
        storage_subdir: str,
        relative_path: str,
        process_result: str,
        process_description: str,
        processor_name: str,
        *,
        processor_code: Optional[str] = None,
    ) -> dict:
        if not (storage_subdir or "").strip():
            raise ValueError("storage_subdir 不能为空")
        if not (relative_path or "").strip():
            raise ValueError("relative_path 不能为空")
        if not (process_result or "").strip():
            raise ValueError("process_result 不能为空")
        if process_description is None:
            raise ValueError("process_description 不能为 None")
        if not (processor_name or "").strip():
            raise ValueError("processor_name 不能为空")

        now = datetime.now(timezone.utc)
        ticket_id_val = (ticket_id or "").strip() or None
        process_result_val = process_result.strip()
        doc: dict[str, Any] = {
            TICKET_ID: ticket_id_val,
            KEY_STORAGE_SUBDIR: storage_subdir.strip(),
            KEY_RELATIVE_PATH: relative_path.strip(),
            PROCESS_RESULT: process_result_val,
            PROCESS_DESCRIPTION: process_description,
            PROCESSOR_NAME: processor_name.strip(),
            PROCESSOR_CODE: (processor_code or "").strip() or None,
            CREATED_AT: now,
            UPDATED_AT: now,
        }
        result = self._repo.insert_one(doc)
        doc[DOC_ID] = result.inserted_id

        # 若文档处理状态为“通过”，则补写 OCR 成功记录（按 doc_metadata._id 幂等定位）。
        # 这里的“通过”通常来自上游调度/比较器返回的 process_result。
        passed = str(process_result_val).strip() in {"通过", "succeeded", "success", "passed", "pass"}
        if passed:
            # 使用局部 import 规避 doc_metadata_service 对 DocHandleService 的循环依赖。
            from .doc_metadata_service import DocMetadataService
            from .doc_ocr_record_service import DocOcrRecordService

            meta = DocMetadataService().get_one(doc[KEY_STORAGE_SUBDIR], doc[KEY_RELATIVE_PATH])
            document_id = (meta or {}).get(RESPONSE_ID)
            if document_id:
                DocOcrRecordService().upsert_ocr_record(
                    doc[KEY_STORAGE_SUBDIR],
                    doc[KEY_RELATIVE_PATH],
                    ticket_id=ticket_id_val,
                    document_id=str(document_id)
                )

        return self._serialize(doc)

    def get_one(self, record_id: str) -> Optional[dict]:
        oid = self._parse_id(record_id)
        if oid is None:
            return None
        doc = self._repo.find_one({DOC_ID: oid})
        return self._serialize(doc) if doc else None

    def list_records(
        self,
        ticket_id: Optional[str] = None,
        storage_subdir: Optional[str] = None,
        relative_path: Optional[str] = None,
        processor_code: Optional[str] = None,
        skip: int = 0,
        limit: int = 20,
    ) -> tuple[int, list[dict]]:
        limit = min(limit, 100)
        query: dict[str, Any] = {}
        if ticket_id and str(ticket_id).strip():
            query[TICKET_ID] = ticket_id.strip()
        if storage_subdir and str(storage_subdir).strip():
            query[KEY_STORAGE_SUBDIR] = storage_subdir.strip()
        if relative_path and str(relative_path).strip():
            query[KEY_RELATIVE_PATH] = relative_path.strip()
        if processor_code and str(processor_code).strip():
            query[PROCESSOR_CODE] = processor_code.strip()

        total = self._repo.collection.count_documents(query)
        cursor = (
            self._repo.find(query)
            .sort(UPDATED_AT, -1)
            .skip(skip)
            .limit(limit)
        )
        rows = [self._serialize(d) for d in cursor]
        return (total, rows)

    def get_latest_by_doc_keys(
        self,
        keys: list[tuple[str, str]],
    ) -> dict[tuple[str, str], dict]:
        """
        按 (storage_subdir, relative_path) 批量查询各自最新一条处理记录。
        """
        seen: set[tuple[str, str]] = set()
        or_clauses: list[dict[str, Any]] = []
        for storage_subdir, relative_path in keys:
            if not (storage_subdir or "").strip() or not (relative_path or "").strip():
                continue
            k = (storage_subdir.strip(), relative_path.strip())
            if k in seen:
                continue
            seen.add(k)
            or_clauses.append(
                {
                    KEY_STORAGE_SUBDIR: k[0],
                    KEY_RELATIVE_PATH: k[1],
                }
            )
        if not or_clauses:
            return {}

        pipeline: list[dict[str, Any]] = [
            {"$match": {"$or": or_clauses}},
            {"$sort": {UPDATED_AT: -1}},
            {
                "$group": {
                    "_id": {
                        KEY_STORAGE_SUBDIR: f"${KEY_STORAGE_SUBDIR}",
                        KEY_RELATIVE_PATH: f"${KEY_RELATIVE_PATH}",
                    },
                    "doc": {"$first": "$$ROOT"},
                }
            },
        ]
        out: dict[tuple[str, str], dict] = {}
        for row in self._repo.aggregate(pipeline):
            gid = row.get("_id") or {}
            sk = gid.get(KEY_STORAGE_SUBDIR)
            rk = gid.get(KEY_RELATIVE_PATH)
            if sk is None or rk is None:
                continue
            out[(str(sk), str(rk))] = self._serialize(row.get("doc"))
        return out

    @staticmethod
    def _serialize(doc: Optional[dict]) -> dict:
        if doc is None:
            return {}
        return {
            RESPONSE_ID: str(doc.get(DOC_ID, "")),
            TICKET_ID: doc.get(TICKET_ID),
            KEY_STORAGE_SUBDIR: doc.get(KEY_STORAGE_SUBDIR),
            KEY_RELATIVE_PATH: doc.get(KEY_RELATIVE_PATH),
            PROCESS_RESULT: doc.get(PROCESS_RESULT),
            PROCESS_DESCRIPTION: doc.get(PROCESS_DESCRIPTION),
            PROCESSOR_NAME: doc.get(PROCESSOR_NAME),
            PROCESSOR_CODE: doc.get(PROCESSOR_CODE),
            CREATED_AT: doc.get(CREATED_AT).isoformat() if doc.get(CREATED_AT) else None,
            UPDATED_AT: doc.get(UPDATED_AT).isoformat() if doc.get(UPDATED_AT) else None,
        }
