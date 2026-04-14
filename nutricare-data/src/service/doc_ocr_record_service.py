"""
文档 OCR 记录服务：记录每条文档的 OCR 结果与失败信息。

设计要点：
- 幂等定位：唯一键为 document_id（下游返回的任务产物对应 doc_metadata._id 字符串）。
- 单文档单记录：upsert 后始终保留最新一条 OCR 结果（如需多版本可再扩展为带 version 的集合）。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId

import config
from src.constants import (
    CREATED_AT,
    DOC_ID,
    OCR_ENGINE,
    OCR_STATUS,
    ERROR_MESSAGE,
    FINGERPRINT_DOCUMENT_ID,
    KEY_RELATIVE_PATH,
    KEY_STORAGE_SUBDIR,
    RESPONSE_ID,
    TASK_ID,
    TICKET_ID,
    UPDATED_AT,
)
from src.data_layer.mongodb import MongoRepository

# OCR 记录字段（这里使用固定字段名）
OCR_RECORD_STATUS = ("pending", "succeeded", "failed")
DEFAULT_OCR_STATUS = "pending"


class DocOcrRecordService:
    """文档 OCR 记录的增查与失败占位。"""

    def __init__(self) -> None:
        # 兼容：你后续可以在 config.py 显式加 DOC_OCR_RECORD_COLLECTION
        collection = getattr(config, "DOC_OCR_RECORD_COLLECTION", None) or "doc_ocr_record"
        if not collection or not str(collection).strip():
            raise ValueError(
                "DOC_OCR_RECORD_COLLECTION 未配置且无法回退到默认值 doc_ocr_record"
            )
        self._repo = MongoRepository(str(collection).strip())

    @staticmethod
    def _parse_id(record_id: str) -> Optional[ObjectId]:
        return ObjectId(record_id) if record_id and ObjectId.is_valid(record_id) else None

    @staticmethod
    def _normalize_storage_key(storage_subdir: str, relative_path: str) -> tuple[str, str]:
        sd = (storage_subdir or "").strip()
        rp = (relative_path or "").strip()
        if not sd:
            raise ValueError("storage_subdir 不能为空")
        if not rp:
            raise ValueError("relative_path 不能为空")
        return sd, rp

    def upsert_ocr_record(
        self,
        storage_subdir: str,
        relative_path: str,
        *,
        ticket_id: Optional[str] = None,
        document_id: Optional[str] = None,
        task_id: Optional[str] = None,
        ocr_status: str = DEFAULT_OCR_STATUS,
        ocr_engine: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> dict[str, Any]:
        """
        插入或更新 OCR 记录（按 document_id 幂等）。

        返回序列化后的记录。
        """
        sd, rp = self._normalize_storage_key(storage_subdir, relative_path)

        if ocr_status and ocr_status not in OCR_RECORD_STATUS:
            raise ValueError(f"无效 ocr_status，可选：{OCR_RECORD_STATUS}")

        now = datetime.now(timezone.utc)

        doc_id = (document_id or "").strip()
        if not doc_id:
            raise ValueError("document_id 不能为空（作为 doc_ocr_record 的主键唯一定位）")
        if not ObjectId.is_valid(doc_id):
            raise ValueError("document_id 格式无效，须为合法 ObjectId 字符串")

        filter_q = {FINGERPRINT_DOCUMENT_ID: doc_id}
        existing = self._repo.find_one(filter_q)

        set_fields: dict[str, Any] = {
            UPDATED_AT: now,
            OCR_STATUS: ocr_status,
            KEY_STORAGE_SUBDIR: sd,
            KEY_RELATIVE_PATH: rp,
            FINGERPRINT_DOCUMENT_ID: doc_id,
        }

        if ticket_id is not None:
            set_fields[TICKET_ID] = (ticket_id or "").strip() or None

        if task_id is not None:
            set_fields[TASK_ID] = (task_id or "").strip() or None

        if ocr_engine is not None:
            set_fields[OCR_ENGINE] = (ocr_engine or "").strip() or None

        if error_message is not None:
            set_fields[ERROR_MESSAGE] = (error_message or "").strip() or None

        if existing is None:
            set_fields[CREATED_AT] = now
            self._repo.update_one(filter_q, {"$set": set_fields}, upsert=True)
        else:
            self._repo.update_one(filter_q, {"$set": set_fields})

        result = self._repo.find_one(filter_q)
        return self._serialize(result) if result else {}

    def persist_ocr_failure_as_placeholder(
        self,
        storage_subdir: str,
        relative_path: str,
        *,
        ticket_id: Optional[str] = None,
        document_id: Optional[str] = None,
        task_id: Optional[str] = None,
        error_message: str = "",
        ocr_engine: Optional[str] = None,
    ) -> None:
        """
        OCR 失败占位写入：保证 OCR 字段结构存在，便于下游稳定读取。
        """
        self.upsert_ocr_record(
            storage_subdir,
            relative_path,
            ticket_id=ticket_id,
            document_id=document_id,
            task_id=task_id,
            ocr_status="failed",
            ocr_engine=ocr_engine,
            error_message=error_message or "",
        )

    def get_one(self, document_id: str) -> Optional[dict[str, Any]]:
        """按 document_id 查询单条 OCR 记录（主键定位字段）。"""
        doc_id = (document_id or "").strip()
        if not doc_id or not ObjectId.is_valid(doc_id):
            return None
        doc = self._repo.find_one({FINGERPRINT_DOCUMENT_ID: doc_id})
        return self._serialize(doc) if doc else None

    def get_by_id(self, record_id: str) -> Optional[dict[str, Any]]:
        """按 MongoDB _id 查询单条 OCR 记录。"""
        oid = self._parse_id(record_id)
        if oid is None:
            return None
        doc = self._repo.find_one({DOC_ID: oid})
        return self._serialize(doc) if doc else None

    def list_records(
        self,
        *,
        ticket_id: Optional[str] = None,
        ocr_status: Optional[str] = None,
        storage_subdir: Optional[str] = None,
        skip: int = 0,
        limit: int = 20,
    ) -> tuple[int, list[dict[str, Any]]]:
        """分页查询 OCR 记录（按 UPDATED_AT 倒序）。"""
        limit = min(limit, 100)
        query: dict[str, Any] = {}
        if ticket_id and str(ticket_id).strip():
            query[TICKET_ID] = str(ticket_id).strip()
        if ocr_status and str(ocr_status).strip():
            if ocr_status not in OCR_RECORD_STATUS:
                raise ValueError(f"无效 ocr_status，可选：{OCR_RECORD_STATUS}")
            query[OCR_STATUS] = str(ocr_status).strip()
        if storage_subdir and str(storage_subdir).strip():
            query[KEY_STORAGE_SUBDIR] = str(storage_subdir).strip()

        total = self._repo.collection.count_documents(query)
        cursor = (
            self._repo.find(query)
            .sort(UPDATED_AT, -1)
            .skip(skip)
            .limit(limit)
        )
        rows = [self._serialize(d) for d in cursor]
        return total, rows

    @staticmethod
    def _serialize(doc: Optional[dict[str, Any]]) -> dict[str, Any]:
        """将 MongoDB 文档转为可序列化 dict。"""
        if doc is None:
            return {}
        return {
            RESPONSE_ID: str(doc.get(DOC_ID, "")),
            KEY_STORAGE_SUBDIR: doc.get(KEY_STORAGE_SUBDIR),
            KEY_RELATIVE_PATH: doc.get(KEY_RELATIVE_PATH),
            TICKET_ID: doc.get(TICKET_ID),
            FINGERPRINT_DOCUMENT_ID: doc.get(FINGERPRINT_DOCUMENT_ID),
            TASK_ID: doc.get(TASK_ID),
            OCR_STATUS: doc.get(OCR_STATUS),
            OCR_ENGINE: doc.get(OCR_ENGINE),
            ERROR_MESSAGE: doc.get(ERROR_MESSAGE),
            CREATED_AT: doc.get(CREATED_AT).isoformat() if doc.get(CREATED_AT) else None,
            UPDATED_AT: doc.get(UPDATED_AT).isoformat() if doc.get(UPDATED_AT) else None,
        }

