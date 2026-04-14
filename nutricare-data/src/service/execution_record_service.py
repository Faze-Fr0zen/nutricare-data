"""
采集执行记录服务：采集执行记录的创建与查询。
"""
import logging
from datetime import datetime, timezone
from typing import Any, Optional

from bson import ObjectId

from src import config
from src.constants import (
    CREATED_AT,
    DOC_ID,
    MESSAGE,
    FINISHED_AT,
    RESPONSE_ID,
    SCRIPT_ID,
    SCRIPT_PATH,
    STARTED_AT,
    STATUS,
    TASK_ID,
    TICKET_ID,
)
from src.business_layer.collection_manager import get_collection_manager
from src.data_layer.mongodb import MongoRepository

# 执行记录状态（与执行器工单状态一致）
RECORD_STATUS = ["in_progress", "resolved", "closed", "failed"]
DEFAULT_STATUS = "in_progress"


class ExecutionRecordService:
    """采集执行记录的创建与查询服务。"""

    def __init__(self) -> None:
        collection = config.EXECUTION_RECORDS_COLLECTION
        if not collection or not str(collection).strip():
            raise ValueError("配置 EXECUTION_RECORDS_COLLECTION 不能为空")
        self._repo = MongoRepository(collection)

    def create_record(
        self,
        ticket_id: str,
        task_id: Optional[str] = None,
        script_id: Optional[str] = None,
        script_path: Optional[str] = None,
        status: str = DEFAULT_STATUS,
    ) -> dict:
        """
        创建一条采集执行记录。

        :param ticket_id: 关联工单 ID
        :param task_id: 任务 ID（队列/调度侧任务标识，可选）
        :param script_id: 脚本包 ID（与 script_path 二选一或同时存在）
        :param script_path: 脚本路径
        :param status: 初始状态，默认 in_progress
        :return: {"id": str, "ticket_id": str, "task_id": str|None, "status": str, "started_at": str}
        :raises ValueError: 参数无效
        """
        if not ticket_id or not str(ticket_id).strip():
            raise ValueError("ticket_id 不能为空")
        if status and status not in RECORD_STATUS:
            raise ValueError(f"无效状态，可选：{RECORD_STATUS}")

        now = datetime.now(timezone.utc)
        record = {
            TICKET_ID: ticket_id.strip(),
            TASK_ID: (task_id or "").strip() or None,
            SCRIPT_ID: script_id.strip() if script_id else None,
            SCRIPT_PATH: script_path.strip() if script_path else None,
            STATUS: status or DEFAULT_STATUS,
            MESSAGE: None,
            STARTED_AT: now,
            FINISHED_AT: None,
            CREATED_AT: now,
        }
        result = self._repo.insert_one(record)

        return {
            RESPONSE_ID: str(result.inserted_id),
            TICKET_ID: ticket_id.strip(),
            TASK_ID: record[TASK_ID],
            STATUS: record[STATUS],
            STARTED_AT: now.isoformat(),
        }

    @staticmethod
    def _parse_record_id(record_id: str) -> Optional[ObjectId]:
        """校验并解析记录 ID。"""
        return ObjectId(record_id) if record_id and ObjectId.is_valid(record_id) else None

    def get_record(self, record_id: str) -> Optional[dict]:
        """
        根据 ID 查询单条采集执行记录。

        :param record_id: 执行记录 ID
        :return: 记录信息或 None
        """
        oid = self._parse_record_id(record_id)
        if oid is None:
            return None
        doc = self._repo.find_one({DOC_ID: oid})
        return self._serialize(doc) if doc else None

    def list_records(
        self,
        ticket_id: Optional[str] = None,
        status: Optional[str] = None,
        skip: int = 0,
        limit: int = 20,
    ) -> tuple[int, list[dict]]:
        """
        查询采集执行记录列表，支持按工单、状态过滤与分页。

        :param ticket_id: 按工单 ID 过滤
        :param status: 按状态过滤（in_progress, resolved, closed）
        :param skip: 跳过条数
        :param limit: 返回条数上限（最大 100）
        :return: (total, rows) 满足条件的总数与当前页行数据
        """
        limit = min(limit, 100)
        if status and status not in RECORD_STATUS:
            raise ValueError(f"无效状态，可选：{RECORD_STATUS}")

        query: dict[str, Any] = {}
        if ticket_id and str(ticket_id).strip():
            query[TICKET_ID] = ticket_id.strip()
        if status:
            query[STATUS] = status

        total = self._repo.collection.count_documents(query)
        cursor = (
            self._repo.find(query)
            .sort(STARTED_AT, -1)
            .skip(skip)
            .limit(limit)
        )
        rows = [self._serialize(doc) for doc in cursor]
        return (total, rows)

    def count_records_by_ticket(
        self,
        ticket_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """
        统计工单执行次数。

        :param ticket_id: 指定工单 ID；为空时统计所有工单
        :param status: 按状态过滤（in_progress, resolved, closed, failed）
        :return: 统计结果（总次数与按工单次数）
        """
        if status and status not in RECORD_STATUS:
            raise ValueError(f"无效状态，可选：{RECORD_STATUS}")

        match_query: dict[str, Any] = {}
        if ticket_id and str(ticket_id).strip():
            match_query[TICKET_ID] = ticket_id.strip()
        if status:
            match_query[STATUS] = status

        pipeline: list[dict[str, Any]] = []
        if match_query:
            pipeline.append({"$match": match_query})
        pipeline.extend(
            [
                {"$group": {"_id": f"${TICKET_ID}", "execution_count": {"$sum": 1}}},
                {"$sort": {"execution_count": -1}},
            ]
        )

        items = [
            {"ticket_id": doc.get("_id"), "execution_count": doc.get("execution_count", 0)}
            for doc in self._repo.aggregate(pipeline)
        ]
        total_execution_count = sum(item["execution_count"] for item in items)
        return {
            "total_execution_count": total_execution_count,
            "items": items,
        }

    def update_record(
        self,
        record_id: str,
        *,
        status: Optional[str] = None,
        finished_at: Optional[datetime] = None,
        message: Optional[str] = None,
    ) -> Optional[dict]:
        """
        更新执行记录（用于执行结束时写入结果）。

        :param record_id: 记录 ID
        :param status: 状态
        :param finished_at: 结束时间
        :param message: 错误信息
        :return: 更新后的记录或 None
        """
        oid = self._parse_record_id(record_id)
        if oid is None:
            return None
        if status and status not in RECORD_STATUS:
            raise ValueError(f"无效状态，可选：{RECORD_STATUS}")

        update: dict[str, Any] = {}
        if status is not None:
            update[STATUS] = status
        if finished_at is not None:
            update[FINISHED_AT] = finished_at
        if message is not None:
            update[MESSAGE] = message
        if not update:
            return self.get_record(record_id)

        self._repo.update_one({DOC_ID: oid}, {"$set": update})
        return self.get_record(record_id)

    def stop_running_tasks_for_ticket(self, ticket_id: str) -> dict:
        """
        停止指定工单下所有正在运行的采集任务。
        根据执行记录中 status=in_progress 且 ticket_id 匹配的记录找到 task_id，
        调用 CollectionManager.stop_task 发出停止信号；执行器退出时会自动更新记录状态。

        :param ticket_id: 工单 ID
        :return: {"stopped": bool, "task_ids": list[str], "message": str}
        """
        if not ticket_id or not str(ticket_id).strip():
            return {"stopped": False, "task_ids": [], "message": "工单 ID 不能为空"}
        _, records = self.list_records(ticket_id=ticket_id.strip(), status=DEFAULT_STATUS)
        task_ids = [r[TASK_ID] for r in records if r.get(TASK_ID)]
        if not task_ids:
            return {"stopped": False, "task_ids": [], "message": "该工单没有正在运行的任务"}
        manager = get_collection_manager()
        stopped = []
        for tid in task_ids:
            if manager.stop_task(tid):
                stopped.append(tid)
        return {
            "stopped": len(stopped) > 0,
            "task_ids": stopped,
            "message": f"已对 {len(stopped)} 个任务发出停止信号" if stopped else "未找到可停止的任务",
        }

    def stop_task_by_record_id(self, record_id: str) -> dict:
        """
        停止某条执行记录对应的采集任务（单条）。
        仅当记录存在、状态为 in_progress 且有关联 task_id 时发出停止信号。

        :param record_id: 执行记录 ID
        :return: {"stopped": bool, "task_id": str|None, "message": str}
        """
        record = self.get_record(record_id)
        if not record:
            return {"stopped": False, "task_id": None, "message": "执行记录不存在"}
        if record.get(STATUS) != DEFAULT_STATUS:
            return {"stopped": False, "task_id": None, "message": "该执行记录未在运行中，无需停止"}
        task_id = record.get(TASK_ID)
        if not task_id:
            return {"stopped": False, "task_id": None, "message": "该执行记录无关联任务标识"}
        manager = get_collection_manager()
        if not manager.stop_task(task_id):
            return {"stopped": False, "task_id": task_id, "message": "任务已结束或不存在，无法停止"}
        return {"stopped": True, "task_id": task_id, "message": "已发出停止信号"}

    @staticmethod
    def _serialize(doc: Optional[dict]) -> dict:
        """将 MongoDB 文档转为可序列化 dict。"""
        if doc is None:
            return {}
        return {
            RESPONSE_ID: str(doc.get(DOC_ID, "")),
            TICKET_ID: doc.get(TICKET_ID),
            TASK_ID: doc.get(TASK_ID),
            SCRIPT_ID: doc.get(SCRIPT_ID),
            SCRIPT_PATH: doc.get(SCRIPT_PATH),
            STATUS: doc.get(STATUS),
            STARTED_AT: doc.get(STARTED_AT).isoformat() if doc.get(STARTED_AT) else None,
            FINISHED_AT: doc.get(FINISHED_AT).isoformat() if doc.get(FINISHED_AT) else None,
            MESSAGE: doc.get(MESSAGE),
            CREATED_AT: doc.get(CREATED_AT).isoformat() if doc.get(CREATED_AT) else None,
        }
