# 采集后置处理器实现

import logging
import threading
from datetime import datetime, timezone
from typing import Any, Optional

from src.service.execution_record_service import ExecutionRecordService

logger = logging.getLogger(__name__)

_instance: Optional["CollectionPostprocessor"] = None
_instance_lock = threading.Lock()


def get_instance() -> "CollectionPostprocessor":
    """返回 CollectionPostprocessor 单例（线程安全）。"""
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = CollectionPostprocessor()
    return _instance


class CollectionPostprocessor:
    """
    采集后置处理器：在采集任务执行完成后执行结果落库、通知、清理等逻辑。
    会将 success 与 error_message 写入采集执行记录，供前端展示。
    """

    def postprocess(
        self,
        task_id: str,
        task_params: dict[str, Any],
        execution_record_id: Optional[str],
        success: bool,
        error_message: Optional[str] = None,
    ) -> None:
        """
        执行后处理。

        :param task_id: 任务标识（工单 id）
        :param task_params: 任务参数（如 script_path、script_id、script_args）
        :param execution_record_id: 执行记录 ID，为 None 时跳过更新
        :param success: 采集脚本是否执行成功
        :param error_message: 失败时的错误信息（如 requirements.txt 不合法、脚本 stderr），会写入执行记录供前端展示
        """
        if not execution_record_id:
            return
        self._update_execution_record(
            execution_record_id=execution_record_id,
            success=success,
            error_message=error_message,
        )

    def _update_execution_record(
        self,
        *,
        execution_record_id: str,
        success: bool,
        error_message: Optional[str] = None,
    ) -> None:
        """
        根据执行结果更新采集执行记录的状态、结束时间、成功标志与错误信息。

        :param execution_record_id: 执行记录 ID
        :param success: 是否执行成功
        :param error_message: 失败时的错误信息
        """
        now = datetime.now(timezone.utc)
        status = "resolved" if success else "failed"
        try:
            ExecutionRecordService().update_record(
                execution_record_id,
                status=status,
                finished_at=now,
                message=error_message,
            )
        except Exception as e:
            logger.exception(
                "更新执行记录失败 execution_record_id=%s: %s",
                execution_record_id,
                e,
            )
            raise

