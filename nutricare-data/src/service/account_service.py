"""
账户服务：账户的创建、查询、更新、删除、登录、登出业务逻辑。
"""
import hashlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from bson import ObjectId

from src import config
from src.constants import (
    ACCOUNT_ALLOWED_UPDATE_FIELDS,
    ACCOUNT_STATUS_ACTIVE,
    ACCOUNT_STATUSES,
    CREATED_AT,
    DISPLAY_NAME,
    DOC_ID,
    PASSWORD_HASH,
    PHONE,
    RESPONSE_ID,
    ROLE_IDS,
    SESSION_ACCOUNT_ID,
    SESSION_EXPIRES_AT,
    SESSION_TOKEN,
    STATUS,
    UPDATED_AT,
    USERNAME,
)
from src.data_layer.mongodb import MongoRepository

# 登录会话默认有效天数
SESSION_EXPIRE_DAYS = 7


class AccountService:
    """账户的增删改查服务。"""

    def __init__(self) -> None:
        collection = config.ACCOUNTS_COLLECTION
        if not collection or not str(collection).strip():
            raise ValueError("配置 ACCOUNTS_COLLECTION 不能为空")
        self._repo = MongoRepository(collection)
        sessions_coll = getattr(config, "SESSIONS_COLLECTION", None) or "account_sessions"
        if sessions_coll and str(sessions_coll).strip():
            self._sessions_repo = MongoRepository(sessions_coll.strip())
        else:
            self._sessions_repo = None

    def create_account(self, account_data: dict) -> dict:
        """
        创建账户：校验数据并保存到 MongoDB，返回账户信息。

        :param account_data: 账户数据，包含 username, display_name, phone 等
        :return: {"id": str, "username": str, "status": str, "created_at": str}
        :raises ValueError: 数据无效或用户名已存在
        """
        username = (account_data.get(USERNAME) or "").strip()
        if not username:
            raise ValueError("用户名不能为空")

        if self._repo.find_one({USERNAME: username}):
            raise ValueError("用户名已存在")

        display_name = (account_data.get(DISPLAY_NAME) or "").strip() or None
        phone = (account_data.get(PHONE) or "").strip() or None
        status = (account_data.get(STATUS) or "").strip() or ACCOUNT_STATUS_ACTIVE
        self._validate_status(status)
        password_hash = self._hash_password((account_data.get("password") or "").strip() or None)

        now = datetime.now(timezone.utc)
        doc = {
            USERNAME: username,
            DISPLAY_NAME: display_name,
            PHONE: phone,
            STATUS: status,
            ROLE_IDS: [],
            CREATED_AT: now,
            UPDATED_AT: now,
        }
        if password_hash is not None:
            doc[PASSWORD_HASH] = password_hash
        result = self._repo.insert_one(doc)
        return self._serialize({**doc, DOC_ID: result.inserted_id})

    @staticmethod
    def _validate_status(status: str) -> None:
        """校验账户状态。"""
        if status not in ACCOUNT_STATUSES:
            raise ValueError(f"无效状态，可选：{list(ACCOUNT_STATUSES)}")

    def _hash_password(self, password: Optional[str]) -> Optional[str]:
        """对密码做哈希，空密码返回 None。"""
        if not password:
            return None
        salt = (getattr(config, "PASSWORD_SALT", None) or "nutricare-data-salt").strip()
        return hashlib.sha256((salt + password).encode("utf-8")).hexdigest()

    def _verify_password(self, plain: str, stored_hash: Optional[str]) -> bool:
        """校验明文密码与存储的哈希。"""
        if not stored_hash:
            return False
        return self._hash_password(plain) == stored_hash

    @staticmethod
    def _parse_account_id(account_id: str) -> Optional[ObjectId]:
        """校验并解析账户 ID。"""
        return ObjectId(account_id) if account_id and ObjectId.is_valid(account_id) else None

    def get_account(self, account_id: str) -> Optional[dict]:
        """
        根据 ID 查询单个账户。

        :param account_id: 账户 ID
        :return: 账户信息或 None
        """
        oid = self._parse_account_id(account_id)
        if oid is None:
            return None
        doc = self._repo.find_one({DOC_ID: oid})
        return self._serialize(doc) if doc else None

    def get_account_by_username(self, username: str) -> Optional[dict]:
        """
        根据用户名查询单个账户。

        :param username: 用户名
        :return: 账户信息或 None
        """
        if not username or not str(username).strip():
            return None
        doc = self._repo.find_one({USERNAME: username.strip()})
        return self._serialize(doc) if doc else None

    def list_accounts(
        self,
        status: Optional[str] = None,
        skip: int = 0,
        limit: int = 20,
    ) -> dict:
        """
        查询账户列表，支持按状态过滤、分页。

        :param status: 按状态过滤，不传则不过滤
        :param skip: 跳过条数
        :param limit: 最多返回条数
        :return: {"items": list[dict], "total": int}
        """
        query: dict[str, Any] = {}
        if status and str(status).strip():
            self._validate_status(status.strip())
            query[STATUS] = status.strip()

        cursor = self._repo.find(query).skip(skip).limit(limit).sort(CREATED_AT, -1)
        items = [self._serialize(doc) for doc in cursor]
        total = self._repo.collection.count_documents(query)
        return {"items": items, "total": total}

    def update_account(self, account_id: str, update_data: dict) -> Optional[dict]:
        """
        更新账户，仅允许更新指定字段。

        :param account_id: 账户 ID
        :param update_data: 要更新的字段（仅允许 username, display_name, phone, status）
        :return: 更新后的账户信息，不存在或 ID 无效则返回 None
        :raises ValueError: 状态无效或用户名与已有账户冲突
        """
        oid = self._parse_account_id(account_id)
        if oid is None:
            return None
        if not self._repo.find_one({DOC_ID: oid}):
            return None

        allowed = {k: v for k, v in update_data.items() if k in ACCOUNT_ALLOWED_UPDATE_FIELDS}
        if not allowed:
            return self.get_account(account_id)

        if STATUS in allowed and allowed[STATUS] is not None:
            status_val = str(allowed[STATUS]).strip()
            self._validate_status(status_val)
            allowed[STATUS] = status_val
        if USERNAME in allowed:
            uname = (allowed[USERNAME] or "").strip()
            if not uname:
                raise ValueError("用户名不能为空")
            existing = self._repo.find_one({USERNAME: uname})
            if existing and existing[DOC_ID] != oid:
                raise ValueError("用户名已存在")
            allowed[USERNAME] = uname
        if DISPLAY_NAME in allowed:
            allowed[DISPLAY_NAME] = (allowed[DISPLAY_NAME] or "").strip() or None
        if PHONE in allowed:
            allowed[PHONE] = (allowed[PHONE] or "").strip() or None

        allowed[UPDATED_AT] = datetime.now(timezone.utc)
        self._repo.update_one({DOC_ID: oid}, {"$set": allowed})
        return self.get_account(account_id)

    def delete_account(self, account_id: str) -> bool:
        """
        删除账户。

        :param account_id: 账户 ID
        :return: 是否删除成功
        """
        oid = self._parse_account_id(account_id)
        if oid is None:
            return False
        result = self._repo.delete_one({DOC_ID: oid})
        return result.deleted_count > 0

    def set_account_roles(self, account_id: str, role_ids: list) -> Optional[dict]:
        """
        赋权：给账户分配角色（覆盖原角色列表）。
        :param account_id: 账户 ID
        :param role_ids: 角色 ID 列表
        :return: 更新后的账户信息，不存在则 None
        """
        oid = self._parse_account_id(account_id)
        if oid is None:
            return None
        if not self._repo.find_one({DOC_ID: oid}):
            return None
        oids = []
        for i in role_ids or []:
            o = ObjectId(i) if i and ObjectId.is_valid(str(i)) else None
            if o is not None:
                oids.append(o)
        now = datetime.now(timezone.utc)
        self._repo.update_one(
            {DOC_ID: oid},
            {"$set": {ROLE_IDS: oids, UPDATED_AT: now}},
        )
        return self.get_account(account_id)

    def login(self, username: str, password: str) -> dict:
        """
        登录：校验用户名与密码，创建会话并返回 token。

        :param username: 用户名
        :param password: 明文密码
        :return: {"token": str, "account_id": str, "username": str, "expires_at": str}
        :raises ValueError: 用户名/密码错误或账户未激活
        """
        if not self._sessions_repo:
            raise ValueError("会话存储未配置，无法登录")
        username = (username or "").strip()
        password = (password or "").strip()
        if not username or not password:
            raise ValueError("用户名和密码不能为空")

        doc = self._repo.find_one({USERNAME: username})
        if not doc:
            raise ValueError("用户名或密码错误")
        if doc.get(STATUS) != ACCOUNT_STATUS_ACTIVE:
            raise ValueError("账户未激活或已停用")
        stored_hash = doc.get(PASSWORD_HASH)
        if not self._verify_password(password, stored_hash):
            raise ValueError("用户名或密码错误")

        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(days=SESSION_EXPIRE_DAYS)
        token = uuid.uuid4().hex
        self._sessions_repo.insert_one({
            SESSION_TOKEN: token,
            SESSION_ACCOUNT_ID: doc[DOC_ID],
            SESSION_EXPIRES_AT: expires_at,
        })
        account = self.get_account(str(doc[DOC_ID]))
        return {
            "token": token,
            "account_id": str(doc[DOC_ID]),
            "username": doc.get(USERNAME),
            "expires_at": expires_at.isoformat(),
            "account": account,
        }

    def logout(self, token: str) -> bool:
        """
        登出：使当前会话失效（删除服务端会话）。

        :param token: 登录时返回的 token
        :return: 是否找到并删除了会话
        """
        if not self._sessions_repo or not (token or "").strip():
            return False
        result = self._sessions_repo.delete_one({SESSION_TOKEN: token.strip()})
        return result.deleted_count > 0

    def get_account_roles(self, account_id: str) -> list:
        """查询账户拥有的角色列表。"""
        acc = self.get_account(account_id)
        if not acc:
            return []
        ids = acc.get(ROLE_IDS) or []
        if not ids:
            return []
        from src.service.role_service import RoleService
        role_svc = RoleService()
        return role_svc.find_by_ids(ids)

    def get_account_permissions(self, account_id: str) -> list:
        """查询账户拥有的权限列表（由其所有角色的权限合并去重）。"""
        acc = self.get_account(account_id)
        if not acc:
            return []
        role_ids = acc.get(ROLE_IDS) or []
        if not role_ids:
            return []
        from src.service.permission_service import PermissionService
        from src.service.role_service import RoleService
        role_svc = RoleService()
        perm_svc = PermissionService()
        roles = role_svc.find_by_ids(role_ids)
        perm_ids = set()
        for r in roles:
            perm_ids.update(r.get("permission_ids") or [])
        return perm_svc.find_by_ids(list(perm_ids)) if perm_ids else []

    @staticmethod
    def _serialize(doc: Optional[dict]) -> dict:
        """将 MongoDB 文档转为可序列化 dict。"""
        if doc is None:
            return {}
        role_ids = doc.get(ROLE_IDS)
        if isinstance(role_ids, list):
            role_ids = [str(x) for x in role_ids if x is not None]
        else:
            role_ids = []
        return {
            RESPONSE_ID: str(doc.get(DOC_ID, "")),
            USERNAME: doc.get(USERNAME),
            DISPLAY_NAME: doc.get(DISPLAY_NAME),
            PHONE: doc.get(PHONE),
            STATUS: doc.get(STATUS),
            ROLE_IDS: role_ids,
            CREATED_AT: doc.get(CREATED_AT).isoformat() if doc.get(CREATED_AT) else None,
            UPDATED_AT: doc.get(UPDATED_AT).isoformat() if doc.get(UPDATED_AT) else None,
        }
