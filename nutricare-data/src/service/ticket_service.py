"""
工单服务：工单的创建、查询、更新、删除业务逻辑。
"""
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Optional

from bson import ObjectId

import config
from src.constants import (
    CATEGORY,
    CREATED_AT,
    CREATOR_CODE,
    CREATOR_NAME,
    FINISHED_AT,
    DELETED_AT,
    DESCRIPTION,
    DOC_ID,
    EXECUTION_FREQUENCY,
    IS_DELETED,
    RESPONSE_ID,
    SCHEDULED_AT,
    SCRIPT_ARGS,
    SCRIPT_ID,
    SCRIPT_PATH,
    STARTED_AT,
    STATUS,
    TICKET_ID,
    TICKET_ALLOWED_UPDATE_FIELDS,
    TITLE,
    UPDATED_AT,
)
from src.data_layer.mongodb import MongoRepository
from src.service.packag_service import PackagService

if TYPE_CHECKING:
    from src.service.execution_record_service import ExecutionRecordService

# 工单状态（英文，存入数据库）
TICKET_STATUS = ["waiting", "in_progress", "resolved", "closed"]
DEFAULT_STATUS = "waiting"
IN_PROGRESS_STATUS = "in_progress"


class TicketService:

    def __init__(
        self,
        execution_record_service: Optional["ExecutionRecordService"] = None,
    ) -> None:
        collection = config.TICKETS_COLLECTION
        if not collection or not str(collection).strip():
            raise ValueError("配置 TICKETS_COLLECTION 不能为空")
        self._tickets_repo = MongoRepository(collection)
        self._packag_service = PackagService()
        self._execution_record_service = execution_record_service

    def create_ticket(self, ticket_data: dict) -> dict:
        """
        创建工单：校验数据并保存到 MongoDB，返回工单信息。

        :param ticket_data: 工单数据，包含 title, description, category 等
        :return: {"id": str, "title": str, "status": str, "created_at": str}；未配置代码包时为 in_progress，否则为 waiting
        :raises ValueError: 工单数据无效
        """
        title = ticket_data.get(TITLE, "").strip()
        description = ticket_data.get(DESCRIPTION, "").strip()
        creator_name = (ticket_data.get(CREATOR_NAME) or "").strip() or None
        creator_code = (ticket_data.get(CREATOR_CODE) or "").strip() or None
        if not title:
            raise ValueError("工单标题不能为空")

        script_path = (ticket_data.get(SCRIPT_PATH) or "").strip()
        script_id = (ticket_data.get(SCRIPT_ID) or "").strip()
        self.validate_script_params(script_path, script_id)

        category = ticket_data.get(CATEGORY)
        if category is None or (
            isinstance(category, str) and not category.strip()
        ):
            raise ValueError("分类不能为空")

        execution_frequency = ticket_data.get(EXECUTION_FREQUENCY)
        if execution_frequency is None or (
            isinstance(execution_frequency, str) and not execution_frequency.strip()
        ):
            raise ValueError("执行频次不能为空")

        has_package = bool(script_path and script_id)
        initial_status = IN_PROGRESS_STATUS if not has_package else DEFAULT_STATUS

        created_at = datetime.now(timezone.utc)
        ticket_record = {
            TITLE: title,
            DESCRIPTION: description,
            CREATOR_NAME: creator_name,
            CREATOR_CODE: creator_code,
            CATEGORY: ticket_data.get(CATEGORY),
            SCRIPT_ID: script_id or None,
            SCRIPT_PATH: script_path or None,
            SCRIPT_ARGS: ticket_data.get(SCRIPT_ARGS),
            EXECUTION_FREQUENCY: execution_frequency,
            STATUS: initial_status,
            IS_DELETED: False,
            DELETED_AT: None,
            SCHEDULED_AT: ticket_data.get(SCHEDULED_AT),
            CREATED_AT: created_at,
            UPDATED_AT: created_at,
        }
        result = self._tickets_repo.insert_one(ticket_record)

        return {
            RESPONSE_ID: str(result.inserted_id),
            TITLE: title,
            CREATOR_NAME: creator_name,
            CREATOR_CODE: creator_code,
            STATUS: initial_status,
            CREATED_AT: created_at.isoformat(),
        }

    @staticmethod
    def validate_script_params(script_path: str, script_id: str) -> None:
        """两者可同时留空；若任一有值则须同时有值，且 script_id 须为合法 ObjectId。"""
        sp = (script_path or "").strip()
        si = (script_id or "").strip()
        if not sp and not si:
            return
        if not sp or not si:
            raise ValueError("script_path 与 script_id 须同时填写或同时留空")
        if not ObjectId.is_valid(si):
            raise ValueError("script_id 格式无效，须为合法 ObjectId")

    @staticmethod
    def _parse_ticket_id(ticket_id: str) -> Optional[ObjectId]:
        """校验并解析工单 ID，无效则返回 None。"""
        return ObjectId(ticket_id) if ticket_id and ObjectId.is_valid(ticket_id) else None

    def _count_tickets_by_script_id(
        self, script_id: str, exclude_ticket_id: Optional[str] = None
    ) -> int:
        """
        统计引用指定代码包（script_id）的工单数量，可用于判断代码包是否仍被使用。

        :param script_id: 代码包 ID（script_id）
        :param exclude_ticket_id: 可选，排除的工单 ID（如当前正在更新/删除的工单）
        :return: 工单数量
        """
        if not script_id or not ObjectId.is_valid(script_id):
            return 0
        query: dict[str, Any] = {SCRIPT_ID: script_id, IS_DELETED: {"$ne": True}}
        if exclude_ticket_id:
            oid = self._parse_ticket_id(exclude_ticket_id)
            if oid is not None:
                query[DOC_ID] = {"$ne": oid}
        return self._tickets_repo.collection.count_documents(query)

    def get_ticket(self, ticket_id: str) -> Optional[dict]:
        """
        根据 ID 查询单个工单。

        :param ticket_id: 工单 ID
        :return: 工单信息或 None
        """
        oid = self._parse_ticket_id(ticket_id)
        if oid is None:
            return None
        doc = self._tickets_repo.find_one({DOC_ID: oid})
        return self._serialize(doc) if doc else None

    def list_tickets(
        self,
        status: Optional[str] = None,
        skip: int = 0,
        limit: int = 20,
    ) -> list[dict]:
        """
        查询工单列表，支持按状态过滤、分页。

        :param status: 状态过滤（waiting, in_progress, resolved, closed）
        :param skip: 跳过条数
        :param limit: 返回条数上限（最大 100）
        :return: 工单列表
        """
        limit = min(limit, 100)
        if status and status not in TICKET_STATUS:
            raise ValueError(f"无效状态，可选：{TICKET_STATUS}")
        query: dict[str, Any] = {IS_DELETED: {"$ne": True}}
        if status:
            query[STATUS] = status
        cursor = (
            self._tickets_repo.find(query)
            .sort(CREATED_AT, -1)
            .skip(skip)
            .limit(limit)
        )
        return [self._serialize(doc) for doc in cursor]

    def update_ticket(self, ticket_id: str, update_data: dict) -> Optional[dict]:
        """
        更新工单：可修改 title, description, status, category。

        :param ticket_id: 工单 ID
        :param update_data: 要更新的字段
        :return: 更新后的工单信息或 None（未找到）
        """
        oid = self._parse_ticket_id(ticket_id)
        if oid is None:
            return None
        fields = {k: v for k, v in update_data.items() if k in TICKET_ALLOWED_UPDATE_FIELDS and v is not None}
        if STATUS in fields and fields[STATUS] not in TICKET_STATUS:
            raise ValueError(f"无效状态，可选：{TICKET_STATUS}")
        if TITLE in fields:
            title_val = (fields[TITLE] or "").strip() if isinstance(fields[TITLE], str) else fields[TITLE]
            if not title_val:
                raise ValueError("工单标题不能为空")
        if CREATOR_NAME in fields:
            creator_name_val = (fields[CREATOR_NAME] or "").strip() if isinstance(fields[CREATOR_NAME], str) else fields[CREATOR_NAME]
            if not creator_name_val:
                raise ValueError("创建人姓名不能为空")
            fields[CREATOR_NAME] = creator_name_val
        if CREATOR_CODE in fields:
            creator_code_val = (fields[CREATOR_CODE] or "").strip() if isinstance(fields[CREATOR_CODE], str) else fields[CREATOR_CODE]
            if not creator_code_val:
                raise ValueError("创建人编码不能为空")
            fields[CREATOR_CODE] = creator_code_val
        if CATEGORY in fields:
            cat_val = fields[CATEGORY]
            if cat_val is None or (isinstance(cat_val, str) and not cat_val.strip()):
                raise ValueError("分类不能为空")
        if SCRIPT_ID in fields:
            script_id_val = (fields[SCRIPT_ID] or "").strip() if isinstance(fields[SCRIPT_ID], str) else fields[SCRIPT_ID]
            if not script_id_val:
                raise ValueError("script_id 不能为空")
        if SCRIPT_PATH in fields:
            script_path_val = (fields[SCRIPT_PATH] or "").strip() if isinstance(fields[SCRIPT_PATH], str) else fields[SCRIPT_PATH]
            if not script_path_val:
                raise ValueError("script_path 不能为空")
        if EXECUTION_FREQUENCY in fields:
            ef_val = fields[EXECUTION_FREQUENCY]
            if ef_val is None or (isinstance(ef_val, str) and not ef_val.strip()):
                raise ValueError("执行频次不能为空")
        if not fields:
            raise ValueError("没有可更新的字段")

        # 若将状态更新为 resolved 或 closed（停止工单），先停止该工单下所有正在运行的采集任务
        if STATUS in fields and fields[STATUS] in ("resolved", "closed"):
            if self._execution_record_service is not None:
                self._execution_record_service.stop_running_tasks_for_ticket(ticket_id)

        # 若更换了代码包，记录原 script_id，更新后若无其他工单使用则删除原代码包
        old_script_id: Optional[str] = None
        if SCRIPT_ID in fields:
            current_doc = self._tickets_repo.find_one({DOC_ID: oid, IS_DELETED: {"$ne": True}})
            if current_doc:
                old_val = current_doc.get(SCRIPT_ID)
                old_script_id = str(old_val) if old_val else None
                if old_script_id and not ObjectId.is_valid(old_script_id):
                    old_script_id = None

        fields[UPDATED_AT] = datetime.now(timezone.utc)
        result = self._tickets_repo.update_one(
            {DOC_ID: oid, IS_DELETED: {"$ne": True}}, {"$set": fields}
        )
        if result.matched_count == 0:
            return None

        # 若已更换代码包且原代码包不再被任何工单引用，则删除原代码包
        if old_script_id and self._count_tickets_by_script_id(
            old_script_id, exclude_ticket_id=ticket_id
        ) == 0:
            self._packag_service.delete_package(old_script_id)

        return self.get_ticket(ticket_id)

    def delete_ticket(self, ticket_id: str) -> bool:
        """
        逻辑删除工单。若该工单关联的代码包不再被任何未删除工单引用，则一并删除该代码包。

        :param ticket_id: 工单 ID
        :return: 是否删除成功
        """
        oid = self._parse_ticket_id(ticket_id)
        if oid is None:
            return False
        doc = self._tickets_repo.find_one({DOC_ID: oid, IS_DELETED: {"$ne": True}})
        if not doc:
            return False
        script_id = doc.get(SCRIPT_ID)
        script_id = str(script_id) if script_id else None
        if script_id and not ObjectId.is_valid(script_id):
            script_id = None

        now = datetime.now(timezone.utc)
        result = self._tickets_repo.update_one(
            {DOC_ID: oid, IS_DELETED: {"$ne": True}},
            {"$set": {IS_DELETED: True, DELETED_AT: now, UPDATED_AT: now}},
        )
        if result.modified_count == 0:
            return False

        # 若该代码包不再被任何工单引用，则删除代码包
        if script_id and self._count_tickets_by_script_id(script_id) == 0:
            self._packag_service.delete_package(script_id)

        return True

    def list_tickets_to_execute(self) -> list[dict]:
        """
        查询需要执行的工单：
        1. 状态为 waiting 或 in_progress；
        2. 第一次执行时间已过 或 SCHEDULED_AT 为空/未设置；
        3. 若存在上次执行时间（从执行记录表取最近一次 started_at），则需满足执行频率（下次执行时间已到）。

        :return: 满足条件的工单列表
        """
        now = datetime.now(timezone.utc)
        records_coll = config.EXECUTION_RECORDS_COLLECTION
        pipeline = [
            # 1+2: 状态与第一次执行时间
            {
                "$match": {
                    STATUS: {"$in": ["waiting", "in_progress"]},
                    IS_DELETED: {"$ne": True},
                    EXECUTION_FREQUENCY: {"$nin": ["never"]},
                    SCRIPT_PATH: {"$exists": True, "$nin": [None, ""]},
                    SCRIPT_ID: {"$exists": True, "$nin": [None, ""]},
                    "$or": [
                        {SCHEDULED_AT: {"$lte": now}},
                        {SCHEDULED_AT: None},
                        {SCHEDULED_AT: {"$exists": False}},
                    ],
                }
            },
            # 从执行记录表取该工单最近一次执行的 started_at
            {
                "$lookup": {
                    "from": records_coll,
                    "let": {"tid": {"$toString": f"${DOC_ID}"}},
                    "pipeline": [
                        {"$match": {"$expr": {"$eq": [f"${TICKET_ID}", "$$tid"]}}},
                        {"$sort": {STARTED_AT: -1}},
                        {"$limit": 1},
                    ],
                    "as": "last_exec",
                }
            },
            {
                "$set": {
                    # 使用“上次执行已完成时间”作为下次调度基准。
                    # 若最新执行记录存在但 finished_at 为空（执行中），避免把 next_run_at 判定为“可立即执行”。
                    "has_last_exec": {"$gt": [{"$size": "$last_exec"}, 0]},
                    "last_finished_at": {"$arrayElemAt": [f"$last_exec.{FINISHED_AT}", 0]},
                }
            },
            # 计算下次可执行时间（无上次执行则为 null 表示可执行）
            {
                "$set": {
                    "next_run_at": {
                        "$cond": {
                            # 没有历史执行记录：next_run_at=null -> 允许执行
                            "if": {"$eq": ["$has_last_exec", False]},
                            "then": None,
                            "else": {
                                # 有历史记录但上次未完成（finished_at=null）：不允许立即调度
                                "$cond": {
                                    "if": {"$eq": [{"$ifNull": ["$last_finished_at", None]}, None]},
                                    "then": None,
                                    "else": {
                                        "$switch": {
                                            "branches": [
                                                {"case": {"$eq": [f"${EXECUTION_FREQUENCY}", "minutely"]}, "then": {"$dateAdd": {"startDate": "$last_finished_at", "unit": "minute", "amount": 1}}},
                                                {"case": {"$eq": [f"${EXECUTION_FREQUENCY}", "hourly"]}, "then": {"$dateAdd": {"startDate": "$last_finished_at", "unit": "hour", "amount": 1}}},
                                                {"case": {"$eq": [f"${EXECUTION_FREQUENCY}", "daily"]}, "then": {"$dateAdd": {"startDate": "$last_finished_at", "unit": "day", "amount": 1}}},
                                                {"case": {"$eq": [f"${EXECUTION_FREQUENCY}", "weekly"]}, "then": {"$dateAdd": {"startDate": "$last_finished_at", "unit": "week", "amount": 1}}},
                                                {"case": {"$eq": [f"${EXECUTION_FREQUENCY}", "monthly"]}, "then": {"$dateAdd": {"startDate": "$last_finished_at", "unit": "month", "amount": 1}}},
                                                {"case": {"$eq": [f"${EXECUTION_FREQUENCY}", "yearly"]}, "then": {"$dateAdd": {"startDate": "$last_finished_at", "unit": "year", "amount": 1}}},
                                            ],
                                            "default": {"$dateAdd": {"startDate": "$last_finished_at", "unit": "year", "amount": 100}},
                                        }
                                    },
                                }
                            },
                        }
                    }
                }
            },
            # 3: 无上次执行 或 下次执行时间已到
            {
                "$match": {
                    "$or": [
                        {"next_run_at": {"$lte": now}},
                        {
                            "$and": [
                                {"next_run_at": None},
                                # 有历史执行记录但未完成时，next_run_at 仍为 null，此处不允许立即调度
                                {"has_last_exec": False},
                            ]
                        },
                    ]
                }
            },
            {"$sort": {SCHEDULED_AT: 1}},
            {"$limit": 100},
        ]
        cursor = self._tickets_repo.aggregate(pipeline)
        return [self._serialize(doc) for doc in cursor]

    def mark_ticket_in_progress_if_waiting(self, ticket_id: str) -> bool:
        """
        仅当工单当前状态为 waiting 时，将其更新为 in_progress。

        :param ticket_id: 工单 ID
        :return: 是否成功更新（True 表示本次从 waiting 切为 in_progress）
        """
        oid = self._parse_ticket_id(ticket_id)
        if oid is None:
            return False
        result = self._tickets_repo.update_one(
            {DOC_ID: oid, STATUS: DEFAULT_STATUS, IS_DELETED: {"$ne": True}},
            {"$set": {STATUS: IN_PROGRESS_STATUS, UPDATED_AT: datetime.now(timezone.utc)}},
        )
        return result.modified_count > 0

    @staticmethod
    def _serialize(doc: dict) -> dict:
        """将 MongoDB 文档转为可序列化 dict（_id 转 str）。"""
        if doc is None:
            return {}
        return {
            RESPONSE_ID: str(doc.get(DOC_ID, "")),
            TITLE: doc.get(TITLE),
            DESCRIPTION: doc.get(DESCRIPTION),
            CREATOR_NAME: doc.get(CREATOR_NAME),
            CREATOR_CODE: doc.get(CREATOR_CODE),
            CATEGORY: doc.get(CATEGORY),
            SCRIPT_ID: doc.get(SCRIPT_ID),
            SCRIPT_PATH: doc.get(SCRIPT_PATH),
            SCRIPT_ARGS: doc.get(SCRIPT_ARGS),
            EXECUTION_FREQUENCY: doc.get(EXECUTION_FREQUENCY),
            STATUS: doc.get(STATUS),
            SCHEDULED_AT: doc.get(SCHEDULED_AT).isoformat() if doc.get(SCHEDULED_AT) else None,
            CREATED_AT: doc.get(CREATED_AT).isoformat() if doc.get(CREATED_AT) else None,
            UPDATED_AT: doc.get(UPDATED_AT).isoformat() if doc.get(UPDATED_AT) else None,
        }
