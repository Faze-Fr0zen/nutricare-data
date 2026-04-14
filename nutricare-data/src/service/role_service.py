"""
角色服务：角色的创建、查询、更新、删除；给角色赋予权限（赋权）。
"""
import uuid
from datetime import datetime, timezone
from typing import Any, List, Optional

from bson import ObjectId

from src import config
from src.constants import (
    CREATED_AT,
    DESCRIPTION,
    DOC_ID,
    PERMISSION_IDS,
    RESPONSE_ID,
    ROLE_CODE,
    ROLE_NAME,
    ROLE_SORT_ORDER,
    ROLE_STATUS_ACTIVE,
    ROLE_STATUSES,
    STATUS,
    UPDATED_AT,
)
from src.data_layer.mongodb import MongoRepository


class RoleService:
    """角色的增删改查及角色-权限赋权。"""

    def __init__(self) -> None:
        collection = config.ROLES_COLLECTION
        if not collection or not str(collection).strip():
            raise ValueError("配置 ROLES_COLLECTION 不能为空")
        self._repo = MongoRepository(collection)
        from src.service.permission_service import PermissionService
        self._permission_service = PermissionService()

    def create_role(self, data: dict) -> dict:
        """
        创建角色。编码由系统使用 UUID 自动生成。可选 permission_ids（权限 ID 列表）。
        """
        code = uuid.uuid4().hex

        name = (data.get(ROLE_NAME) or "").strip() or None
        description = (data.get(DESCRIPTION) or "").strip() or None
        status = (data.get(STATUS) or "").strip() or ROLE_STATUS_ACTIVE
        self._validate_status(status)
        sort_order = data.get(ROLE_SORT_ORDER)
        if sort_order is not None and not isinstance(sort_order, int):
            try:
                sort_order = int(sort_order)
            except (TypeError, ValueError):
                sort_order = 0
        if sort_order is None:
            sort_order = 0
        permission_ids = self._normalize_permission_ids(data.get(PERMISSION_IDS))
        now = datetime.now(timezone.utc)
        doc = {
            ROLE_CODE: code,
            ROLE_NAME: name,
            DESCRIPTION: description,
            STATUS: status,
            ROLE_SORT_ORDER: sort_order,
            PERMISSION_IDS: permission_ids,
            CREATED_AT: now,
            UPDATED_AT: now,
        }
        result = self._repo.insert_one(doc)
        return self._serialize({**doc, DOC_ID: result.inserted_id})

    def _normalize_permission_ids(self, raw: Any) -> list:
        """将 permission_ids 转为 ObjectId 列表，无效的忽略。"""
        if not raw:
            return []
        out = []
        for item in raw if isinstance(raw, (list, tuple)) else []:
            oid = ObjectId(item) if item and ObjectId.is_valid(str(item)) else None
            if oid is not None:
                out.append(oid)
        return out

    @staticmethod
    def _validate_status(status: str) -> None:
        """校验角色状态。"""
        if status not in ROLE_STATUSES:
            raise ValueError(f"无效状态，可选：{list(ROLE_STATUSES)}")

    @staticmethod
    def _parse_id(role_id: str) -> Optional[ObjectId]:
        return ObjectId(role_id) if role_id and ObjectId.is_valid(role_id) else None

    def get_role(self, role_id: str) -> Optional[dict]:
        """根据 ID 查询角色。"""
        oid = self._parse_id(role_id)
        if oid is None:
            return None
        doc = self._repo.find_one({DOC_ID: oid})
        return self._serialize(doc) if doc else None

    def get_role_by_code(self, code: str) -> Optional[dict]:
        """根据编码查询角色。"""
        if not code or not str(code).strip():
            return None
        doc = self._repo.find_one({ROLE_CODE: code.strip()})
        return self._serialize(doc) if doc else None

    def list_roles(
        self,
        status: Optional[str] = None,
        skip: int = 0,
        limit: int = 100,
    ) -> dict:
        """分页查询角色列表，支持按状态过滤。"""
        query: dict[str, Any] = {}
        if status and str(status).strip():
            self._validate_status(status.strip())
            query[STATUS] = status.strip()
        cursor = (
            self._repo.find(query)
            .skip(skip)
            .limit(limit)
            .sort([(ROLE_SORT_ORDER, 1), (CREATED_AT, -1)])
        )
        items = [self._serialize(doc) for doc in cursor]
        total = self._repo.collection.count_documents(query)
        return {"items": items, "total": total}

    def update_role(self, role_id: str, update_data: dict) -> Optional[dict]:
        """更新角色。允许更新 code, name, description；改 code 时校验唯一。"""
        oid = self._parse_id(role_id)
        if oid is None:
            return None
        if not self._repo.find_one({DOC_ID: oid}):
            return None

        allowed = {}
        if STATUS in update_data and update_data[STATUS] is not None:
            status_val = str(update_data[STATUS]).strip()
            self._validate_status(status_val)
            allowed[STATUS] = status_val
        if ROLE_CODE in update_data:
            code = (update_data.get(ROLE_CODE) or "").strip()
            if not code:
                raise ValueError("角色编码不能为空")
            existing = self._repo.find_one({ROLE_CODE: code})
            if existing and existing[DOC_ID] != oid:
                raise ValueError("角色编码已存在")
            allowed[ROLE_CODE] = code
        if ROLE_NAME in update_data:
            allowed[ROLE_NAME] = (update_data.get(ROLE_NAME) or "").strip() or None
        if DESCRIPTION in update_data:
            allowed[DESCRIPTION] = (update_data.get(DESCRIPTION) or "").strip() or None
        if ROLE_SORT_ORDER in update_data and update_data[ROLE_SORT_ORDER] is not None:
            try:
                allowed[ROLE_SORT_ORDER] = int(update_data[ROLE_SORT_ORDER])
            except (TypeError, ValueError):
                pass
        if not allowed:
            return self.get_role(role_id)

        allowed[UPDATED_AT] = datetime.now(timezone.utc)
        self._repo.update_one({DOC_ID: oid}, {"$set": allowed})
        return self.get_role(role_id)

    def delete_role(self, role_id: str) -> bool:
        """删除角色。"""
        oid = self._parse_id(role_id)
        if oid is None:
            return False
        result = self._repo.delete_one({DOC_ID: oid})
        return result.deleted_count > 0

    def set_role_permissions(self, role_id: str, permission_ids: List[str]) -> Optional[dict]:
        """
        赋权：给角色设置权限列表（覆盖原权限）。
        :param role_id: 角色 ID
        :param permission_ids: 权限 ID 列表
        :return: 更新后的角色信息，不存在则 None
        """
        oid = self._parse_id(role_id)
        if oid is None:
            return None
        if not self._repo.find_one({DOC_ID: oid}):
            return None
        oids = self._normalize_permission_ids(permission_ids)
        now = datetime.now(timezone.utc)
        self._repo.update_one(
            {DOC_ID: oid},
            {"$set": {PERMISSION_IDS: oids, UPDATED_AT: now}},
        )
        return self.get_role(role_id)

    def get_role_permissions(self, role_id: str) -> Optional[list[dict]]:
        """查询角色拥有的权限列表。角色不存在返回 None。"""
        role = self.get_role(role_id)
        if not role:
            return None
        ids = role.get(PERMISSION_IDS) or []
        if not ids:
            return []
        return self._permission_service.find_by_ids([str(i) for i in ids])

    def find_by_ids(self, ids: list[str]) -> list[dict]:
        """根据 ID 列表批量查询角色（用于账户赋权解析）。"""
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
        pid_list = doc.get(PERMISSION_IDS)
        if isinstance(pid_list, list):
            permission_ids = [str(x) for x in pid_list if x is not None]
        else:
            permission_ids = []
        return {
            RESPONSE_ID: str(doc.get(DOC_ID, "")),
            ROLE_CODE: doc.get(ROLE_CODE),
            ROLE_NAME: doc.get(ROLE_NAME),
            DESCRIPTION: doc.get(DESCRIPTION),
            STATUS: doc.get(STATUS),
            ROLE_SORT_ORDER: doc.get(ROLE_SORT_ORDER, 0),
            PERMISSION_IDS: permission_ids,
            CREATED_AT: doc.get(CREATED_AT).isoformat() if doc.get(CREATED_AT) else None,
            UPDATED_AT: doc.get(UPDATED_AT).isoformat() if doc.get(UPDATED_AT) else None,
        }
