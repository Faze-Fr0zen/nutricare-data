"""
权限服务：权限的创建、查询、更新、删除。
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId

from src import config
from src.constants import (
    CREATED_AT,
    DESCRIPTION,
    DOC_ID,
    PARENT_ID,
    PERMISSION_CODE,
    PERMISSION_NAME,
    PERMISSION_STATUS_ACTIVE,
    PERMISSION_STATUSES,
    RESPONSE_ID,
    SORT_ORDER,
    STATUS,
    UPDATED_AT,
)
from src.data_layer.mongodb import MongoRepository


class PermissionService:
    """权限的增删改查服务。"""

    def __init__(self) -> None:
        collection = config.PERMISSIONS_COLLECTION
        if not collection or not str(collection).strip():
            raise ValueError("配置 PERMISSIONS_COLLECTION 不能为空")
        self._repo = MongoRepository(collection)

    def create_permission(self, data: dict) -> dict:
        """
        创建权限。编码由系统使用 UUID 自动生成。

        :param data: 可选 name, description, status, parent_id
        :return: 创建后的权限信息
        """
        code = uuid.uuid4().hex

        name = (data.get(PERMISSION_NAME) or "").strip() or None
        description = (data.get(DESCRIPTION) or "").strip() or None
        status = (data.get(STATUS) or "").strip() or PERMISSION_STATUS_ACTIVE
        self._validate_status(status)
        parent_id = self._parse_parent_id(data.get(PARENT_ID))
        if parent_id is not None and not self._repo.find_one({DOC_ID: parent_id}):
            raise ValueError("父权限不存在")
        now = datetime.now(timezone.utc)
        sort_order = data.get(SORT_ORDER)
        if sort_order is not None and not isinstance(sort_order, int):
            try:
                sort_order = int(sort_order)
            except (TypeError, ValueError):
                sort_order = None
        doc = {
            PERMISSION_CODE: code,
            PERMISSION_NAME: name,
            DESCRIPTION: description,
            STATUS: status,
            PARENT_ID: parent_id,
            CREATED_AT: now,
            UPDATED_AT: now,
        }
        if sort_order is not None:
            doc[SORT_ORDER] = sort_order
        result = self._repo.insert_one(doc)
        return self._serialize({**doc, DOC_ID: result.inserted_id})

    @staticmethod
    def _validate_status(status: str) -> None:
        """校验权限状态。"""
        if status not in PERMISSION_STATUSES:
            raise ValueError(f"无效状态，可选：{list(PERMISSION_STATUSES)}")

    @staticmethod
    def _parse_id(perm_id: str) -> Optional[ObjectId]:
        """解析权限 ID。"""
        return ObjectId(perm_id) if perm_id and ObjectId.is_valid(perm_id) else None

    def _parse_parent_id(self, raw: Any) -> Optional[ObjectId]:
        """解析父权限 ID，空字符串/None 视为顶级返回 None。"""
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return None
        return self._parse_id(str(raw))

    def get_permission(self, permission_id: str) -> Optional[dict]:
        """根据 ID 查询权限。"""
        oid = self._parse_id(permission_id)
        if oid is None:
            return None
        doc = self._repo.find_one({DOC_ID: oid})
        return self._serialize(doc) if doc else None

    def get_permission_by_code(self, code: str) -> Optional[dict]:
        """根据编码查询权限。"""
        if not code or not str(code).strip():
            return None
        doc = self._repo.find_one({PERMISSION_CODE: code.strip()})
        return self._serialize(doc) if doc else None

    def _get_descendant_ids(self, permission_id: ObjectId) -> set:
        """获取某权限的所有后代 ID（用于防止父子循环）。"""
        seen: set = set()
        current = [permission_id]
        while current:
            next_layer = []
            for pid in current:
                if pid in seen:
                    continue
                seen.add(pid)
                for doc in self._repo.find({PARENT_ID: pid}):
                    next_layer.append(doc[DOC_ID])
            current = next_layer
        return seen

    def list_permissions(
        self,
        status: Optional[str] = None,
        parent_id: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> dict:
        """
        分页查询权限列表，支持按状态、父级过滤。parent_id 为空或 "root" 表示仅查顶级。
        :return: {"items": list[dict], "total": int}
        """
        query: dict[str, Any] = {}
        if status and str(status).strip():
            self._validate_status(status.strip())
            query[STATUS] = status.strip()
        if parent_id is not None:
            if str(parent_id).strip() in ("", "root"):
                query["$or"] = [{PARENT_ID: None}, {PARENT_ID: {"$exists": False}}]
            else:
                poid = self._parse_id(str(parent_id).strip())
                if poid is not None:
                    query[PARENT_ID] = poid
        cursor = (
            self._repo.find(query)
            .skip(skip)
            .limit(limit)
            .sort([(SORT_ORDER, 1), (CREATED_AT, 1)])
        )
        items = [self._serialize(doc) for doc in cursor]
        total = self._repo.collection.count_documents(query)
        return {"items": items, "total": total}

    def update_permission(self, permission_id: str, update_data: dict) -> Optional[dict]:
        """
        更新权限。仅允许更新 name, description, code, status；改 code 时校验唯一。
        """
        oid = self._parse_id(permission_id)
        if oid is None:
            return None
        if not self._repo.find_one({DOC_ID: oid}):
            return None

        allowed = {}
        if STATUS in update_data and update_data[STATUS] is not None:
            status_val = str(update_data[STATUS]).strip()
            self._validate_status(status_val)
            allowed[STATUS] = status_val
        if PERMISSION_CODE in update_data:
            code = (update_data.get(PERMISSION_CODE) or "").strip()
            if not code:
                raise ValueError("权限编码不能为空")
            existing = self._repo.find_one({PERMISSION_CODE: code})
            if existing and existing[DOC_ID] != oid:
                raise ValueError("权限编码已存在")
            allowed[PERMISSION_CODE] = code
        if PERMISSION_NAME in update_data:
            allowed[PERMISSION_NAME] = (update_data.get(PERMISSION_NAME) or "").strip() or None
        if DESCRIPTION in update_data:
            allowed[DESCRIPTION] = (update_data.get(DESCRIPTION) or "").strip() or None
        if PARENT_ID in update_data:
            new_parent = self._parse_parent_id(update_data.get(PARENT_ID))
            if new_parent is not None:
                if new_parent == oid:
                    raise ValueError("父权限不能为自身")
                if not self._repo.find_one({DOC_ID: new_parent}):
                    raise ValueError("父权限不存在")
                descendants = self._get_descendant_ids(oid)
                if new_parent in descendants:
                    raise ValueError("父权限不能为当前权限的后代，否则将形成循环")
            allowed[PARENT_ID] = new_parent
        if SORT_ORDER in update_data:
            val = update_data.get(SORT_ORDER)
            if val is None:
                allowed[SORT_ORDER] = None
            elif isinstance(val, int):
                allowed[SORT_ORDER] = val
            else:
                try:
                    allowed[SORT_ORDER] = int(val)
                except (TypeError, ValueError):
                    pass
        if not allowed:
            return self.get_permission(permission_id)

        allowed[UPDATED_AT] = datetime.now(timezone.utc)
        self._repo.update_one({DOC_ID: oid}, {"$set": allowed})
        return self.get_permission(permission_id)

    def delete_permission(self, permission_id: str) -> bool:
        """删除权限。"""
        oid = self._parse_id(permission_id)
        if oid is None:
            return False
        result = self._repo.delete_one({DOC_ID: oid})
        return result.deleted_count > 0

    def get_children(self, permission_id: str) -> list[dict]:
        """查询某权限的直接子权限列表。"""
        oid = self._parse_id(permission_id)
        if oid is None:
            return []
        cursor = self._repo.find({PARENT_ID: oid}).sort([(SORT_ORDER, 1), (CREATED_AT, 1)])
        return [self._serialize(doc) for doc in cursor]

    def find_by_ids(self, ids: list[str]) -> list[dict]:
        """根据 ID 列表批量查询权限（用于赋权解析）。返回已序列化列表。"""
        oids = []
        for i in ids:
            o = self._parse_id(i)
            if o is not None:
                oids.append(o)
        if not oids:
            return []
        cursor = self._repo.find({DOC_ID: {"$in": oids}})
        return [self._serialize(doc) for doc in cursor]

    @staticmethod
    def _serialize(doc: Optional[dict]) -> dict:
        if doc is None:
            return {}
        pid = doc.get(PARENT_ID)
        return {
            RESPONSE_ID: str(doc.get(DOC_ID, "")),
            PERMISSION_CODE: doc.get(PERMISSION_CODE),
            PERMISSION_NAME: doc.get(PERMISSION_NAME),
            DESCRIPTION: doc.get(DESCRIPTION),
            STATUS: doc.get(STATUS),
            PARENT_ID: str(pid) if pid is not None else None,
            SORT_ORDER: doc.get(SORT_ORDER),
            CREATED_AT: doc.get(CREATED_AT).isoformat() if doc.get(CREATED_AT) else None,
            UPDATED_AT: doc.get(UPDATED_AT).isoformat() if doc.get(UPDATED_AT) else None,
        }
