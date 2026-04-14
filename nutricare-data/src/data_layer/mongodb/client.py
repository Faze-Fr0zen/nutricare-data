# MongoDB 连接与数据库访问（支持普通 URL、带认证、SRV）

import threading
from typing import Any, Optional

from src import config
from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.cursor import Cursor
from pymongo.database import Database
from pymongo.results import DeleteResult, InsertOneResult, InsertManyResult, UpdateResult

_client: Optional[MongoClient] = None
_client_lock = threading.Lock()


def _build_client_kwargs() -> dict[str, Any]:
    """根据 config 构建 MongoClient 的额外参数。"""
    kwargs: dict[str, Any] = {}
    auth_source = getattr(config, "MONGODB_AUTH_SOURCE", None)
    if auth_source and str(auth_source).strip():
        kwargs["authSource"] = auth_source.strip()
    return kwargs


def get_collection(collection_name: str, db_name: Optional[str] = None) -> Collection:
    """
    获取集合。未传 db_name 时使用 config.MONGODB_DB。
    """
    if not collection_name or not str(collection_name).strip():
        raise ValueError("collection_name 不能为空")
    db = get_database(db_name)
    return db[collection_name.strip()]


def get_mongo_client() -> MongoClient:
    """
    获取 MongoDB 客户端单例。
    支持：
    - 普通：mongodb://host:port
    - 带用户名密码：mongodb://username:password@host:port/
    - 指定认证源：在 config 中设置 MONGODB_AUTH_SOURCE（如 "admin"）
    - SRV（Atlas）：mongodb+srv://user:pass@cluster0.xxxxx.mongodb.net/
    """
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                url = getattr(config, "MONGODB_URL", None)
                if not url or not str(url).strip():
                    raise ValueError("config.MONGODB_URL 未配置或为空")
                kwargs = _build_client_kwargs()
                _client = MongoClient(url, **kwargs)
    return _client


def get_database(name: Optional[str] = None) -> Database:
    """
    获取数据库实例。未传 name 时使用 config.MONGODB_DB。
    """
    db_name = (name or getattr(config, "MONGODB_DB", None) or "").strip()
    if not db_name:
        raise ValueError("config.MONGODB_DB 未配置或为空，或请传入数据库名")
    return get_mongo_client()[db_name]


class MongoRepository:
    """
    集合的增删改查封装：选择集合后提供查询、新增、修改、删除。
    """

    def __init__(self, collection_name: str, db_name: Optional[str] = None) -> None:
        self._coll = get_collection(collection_name, db_name)

    @property
    def collection(self) -> Collection:
        """当前集合。"""
        return self._coll

    def find(self, filter: Optional[dict[str, Any]] = None, **kwargs: Any) -> Cursor:
        """查询多条。filter 为 None 时查全部。"""
        return self._coll.find(filter or {}, **kwargs)

    def find_one(
        self, filter: Optional[dict[str, Any]] = None, **kwargs: Any
    ) -> Optional[dict[str, Any]]:
        """查询单条。"""
        return self._coll.find_one(filter or {}, **kwargs)

    def insert_one(self, document: dict[str, Any], **kwargs: Any) -> InsertOneResult:
        """新增一条。"""
        return self._coll.insert_one(document, **kwargs)

    def insert_many(
        self, documents: list[dict[str, Any]], **kwargs: Any
    ) -> InsertManyResult:
        """新增多条。"""
        return self._coll.insert_many(documents, **kwargs)

    def update_one(
        self, filter: dict[str, Any], update: dict[str, Any], **kwargs: Any
    ) -> UpdateResult:
        """修改一条。"""
        return self._coll.update_one(filter, update, **kwargs)

    def update_many(
        self, filter: dict[str, Any], update: dict[str, Any], **kwargs: Any
    ) -> UpdateResult:
        """修改多条。"""
        return self._coll.update_many(filter, update, **kwargs)

    def delete_one(self, filter: dict[str, Any], **kwargs: Any) -> DeleteResult:
        """删除一条。"""
        return self._coll.delete_one(filter, **kwargs)

    def delete_many(self, filter: dict[str, Any], **kwargs: Any) -> DeleteResult:
        """删除多条。"""
        return self._coll.delete_many(filter, **kwargs)

    def aggregate(self, pipeline: list[dict[str, Any]], **kwargs: Any) -> Any:
        """聚合查询。"""
        return self._coll.aggregate(pipeline, **kwargs)
