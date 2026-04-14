# 采集管理器 - 任务开始/停止，具体任务在 collection_executor 子线程中执行

from src.business_layer.collection_manager.manager import get_collection_manager
from src.business_layer.collection_manager.scheduler import (
    DEFAULT_INTERVAL_SECONDS,
    PendingTaskScheduler,
)

__all__ = [
    "DEFAULT_INTERVAL_SECONDS",
    "get_collection_manager",
    "PendingTaskScheduler",
]
