"""
MongoDB 索引初始化：启动时自动创建必要的索引/唯一约束。

说明：
- create_index 是幂等的（同名索引会复用），但 unique 索引在已有脏数据存在时可能失败；
  这里会捕获异常并记录日志，避免影响服务启动。
- 如需强制修复历史脏数据，应先清洗集合中违反唯一约束的重复记录。
"""

from __future__ import annotations

import logging

from pymongo import ASCENDING, DESCENDING
from pymongo.collection import Collection
from pymongo.errors import OperationFailure

import config
from src.constants import (
    CREATED_AT,
    FINGERPRINT_DOCUMENT_ID,
    KEY_RELATIVE_PATH,
    KEY_STORAGE_SUBDIR,
    PERMISSION_CODE,
    ROLE_CODE,
    SCHEDULED_AT,
    SESSION_EXPIRES_AT,
    SESSION_TOKEN,
    STARTED_AT,
    STATUS,
    TICKET_ID,
    UPDATED_AT,
    IS_DELETED,
    USERNAME,
    SORT_ORDER,
)
from src.data_layer.mongodb.client import get_database

logger = logging.getLogger(__name__)


def _safe_create_index(coll: Collection, keys: list[tuple[str, int]], *, unique: bool, name: str) -> None:
    """
    安全创建索引：发生错误（例如 unique 冲突）时只记录日志，不中断启动。
    """
    try:
        coll.create_index(keys, unique=unique, name=name)
        logger.info("Mongo index ensured: %s.%s(%s) unique=%s", coll.name, name, keys, unique)
    except OperationFailure as e:
        # unique 索引在已有重复数据时会触发 E11000
        logger.warning(
            "Mongo index create failed (ignored): %s.%s unique=%s keys=%s err=%s",
            coll.name,
            name,
            unique,
            keys,
            str(e),
        )
    except Exception as e:  # pragma: no cover - 防御式兜底
        logger.warning(
            "Mongo index create failed (ignored): %s.%s unique=%s keys=%s err=%s",
            coll.name,
            name,
            unique,
            keys,
            str(e),
        )


def ensure_mongo_indexes() -> None:
    """
    创建所有关键集合的索引：
    - 唯一约束：防止重复写入造成脏数据
    - TTL：自动清理过期 session
    - 必要的复合索引：加速按文档键/工单键的查询和 $lookup
    """

    db = get_database()

    # ========== doc_metadata ==========
    doc_metadata = db[config.METADATA_COLLECTION]
    _safe_create_index(
        doc_metadata,
        [(KEY_STORAGE_SUBDIR, ASCENDING), (KEY_RELATIVE_PATH, ASCENDING)],
        unique=True,
        name="uq_doc_metadata_storage_subdir_relative_path",
    )
    _safe_create_index(
        doc_metadata,
        [(UPDATED_AT, DESCENDING)],
        unique=False,
        name="idx_doc_metadata_updated_at_desc",
    )
    _safe_create_index(
        doc_metadata,
        [(TICKET_ID, ASCENDING), (STATUS, ASCENDING), (UPDATED_AT, DESCENDING)],
        unique=False,
        name="idx_doc_metadata_ticket_status_updated_at_desc",
    )

    # ========== doc_processing ==========
    doc_processing = db[config.DOC_PROCESSING_COLLECTION]
    _safe_create_index(
        doc_processing,
        [(KEY_STORAGE_SUBDIR, ASCENDING), (KEY_RELATIVE_PATH, ASCENDING), (UPDATED_AT, DESCENDING)],
        unique=False,
        name="idx_doc_processing_dockey_updated_at_desc",
    )
    _safe_create_index(
        doc_processing,
        [(TICKET_ID, ASCENDING), (UPDATED_AT, DESCENDING)],
        unique=False,
        name="idx_doc_processing_ticket_updated_at_desc",
    )

    # ========== doc_hash ==========
    doc_hash = db[config.DOC_HASH_COLLECTION]
    _safe_create_index(
        doc_hash,
        [(FINGERPRINT_DOCUMENT_ID, ASCENDING)],
        unique=True,
        name="uq_doc_hash_document_id",
    )

    # ========== doc_ocr_record ==========
    doc_ocr_record_coll_name = getattr(config, "DOC_OCR_RECORD_COLLECTION", None) or "doc_ocr_record"
    doc_ocr_record = db[str(doc_ocr_record_coll_name).strip()]
    _safe_create_index(
        doc_ocr_record,
        [(FINGERPRINT_DOCUMENT_ID, ASCENDING)],
        unique=True,
        name="uq_doc_ocr_record_document_id",
    )
    _safe_create_index(
        doc_ocr_record,
        [(UPDATED_AT, DESCENDING)],
        unique=False,
        name="idx_doc_ocr_record_updated_at_desc",
    )

    # ========== accounts / roles / permissions ==========
    accounts = db[config.ACCOUNTS_COLLECTION]
    _safe_create_index(accounts, [(USERNAME, ASCENDING)], unique=True, name="uq_accounts_username")

    roles = db[config.ROLES_COLLECTION]
    _safe_create_index(roles, [(ROLE_CODE, ASCENDING)], unique=True, name="uq_roles_code")

    permissions = db[config.PERMISSIONS_COLLECTION]
    _safe_create_index(permissions, [(PERMISSION_CODE, ASCENDING)], unique=True, name="uq_permissions_code")
    _safe_create_index(
        permissions,
        [(STATUS, ASCENDING), (SORT_ORDER, ASCENDING), (CREATED_AT, DESCENDING)],
        unique=False,
        name="idx_permissions_status_sort_created_at_desc",
    )

    # ========== account_sessions ==========
    sessions_coll_name = getattr(config, "SESSIONS_COLLECTION", None) or ""
    if sessions_coll_name:
        sessions = db[str(sessions_coll_name).strip()]
        try:
            sessions.create_index(
                [(SESSION_EXPIRES_AT, ASCENDING)],
                expireAfterSeconds=0,
                name="idx_account_sessions_ttl_expires_at",
            )
        except OperationFailure as e:
            logger.warning("Mongo TTL index create failed (ignored): %s err=%s", sessions.name, str(e))
        _safe_create_index(
            sessions,
            [(SESSION_TOKEN, ASCENDING)],
            unique=False,
            name="idx_account_sessions_token",
        )

    # ========== tickets ==========
    tickets = db[config.TICKETS_COLLECTION]
    _safe_create_index(
        tickets,
        [(STATUS, ASCENDING), (IS_DELETED, ASCENDING), (SCHEDULED_AT, ASCENDING)],
        unique=False,
        name="idx_tickets_status_is_deleted_scheduled_at",
    )
    _safe_create_index(
        tickets,
        [(CREATED_AT, DESCENDING)],
        unique=False,
        name="idx_tickets_created_at_desc",
    )

    # ========== execution_records ==========
    execution_records = db[config.EXECUTION_RECORDS_COLLECTION]
    _safe_create_index(
        execution_records,
        [(TICKET_ID, ASCENDING), (STARTED_AT, DESCENDING)],
        unique=False,
        name="idx_execution_records_ticket_started_at_desc",
    )
    _safe_create_index(
        execution_records,
        [(TICKET_ID, ASCENDING), (STATUS, ASCENDING), (STARTED_AT, DESCENDING)],
        unique=False,
        name="idx_execution_records_ticket_status_started_at_desc",
    )

    # ========== packages ==========
    # 目前代码未强依赖 packages 的唯一约束；这里仅加 md5/sha256 访问加速（非 unique）。
    packages = db[config.PACKAGES_COLLECTION]
    # 注意：constants 里未必提供 SHA256/MD5 常量导入，这里为避免额外 import 不做索引。
    # 若你希望加上 packages(md5/sha256) 的索引，我可以在下一步补齐。


