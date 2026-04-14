"""任务队列：用于缓存待执行工单，供执行管理器消费；支持按主题分流。"""

from queue import Empty, Queue
from threading import Lock
from typing import Optional

from src.constants import RESPONSE_ID

_instance: Optional["TaskQueue"] = None
_instance_lock = Lock()

# 未指定主题时的默认队列名（与消费者 get() 不传 topic 时一致）
DEFAULT_TASK_QUEUE_TOPIC = "default"


def get_task_queue() -> "TaskQueue":
    """获取任务队列单例。"""
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = TaskQueue()
    return _instance


class TaskQueue:
    """线程安全任务队列，按主题隔离；同一主题内按工单 id 去重。"""

    def __init__(self) -> None:
        self._queues: dict[str, Queue[dict]] = {}
        self._lock = Lock()
        self._enqueued_ids: set[tuple[str, str]] = set()

    def _ensure_queue_locked(self, topic: str) -> Queue[dict]:
        q = self._queues.get(topic)
        if q is None:
            q = Queue()
            self._queues[topic] = q
        return q

    @staticmethod
    def _normalize_topic(raw: object) -> str:
        if raw is None:
            return DEFAULT_TASK_QUEUE_TOPIC
        s = str(raw).strip()
        return s if s else DEFAULT_TASK_QUEUE_TOPIC

    def put_many(self, tasks: list[dict], topic: Optional[str] = None) -> int:
        """
        批量入队，按 (主题, 工单 id) 去重（同一时刻同一主题下只保留一份）。

        :param topic: 本批统一主题；不传则使用 DEFAULT_TASK_QUEUE_TOPIC
        :return: 实际入队数量
        """
        t = self._normalize_topic(topic)
        count = 0
        with self._lock:
            for task in tasks:
                task_id = (task or {}).get(RESPONSE_ID)
                if not task_id:
                    continue
                if (t, task_id) in self._enqueued_ids:
                    continue
                self._ensure_queue_locked(t).put(task)
                self._enqueued_ids.add((t, task_id))
                count += 1
        return count

    def get(self, topic: Optional[str] = None, timeout: float = 1.0) -> Optional[dict]:
        """
        阻塞从指定主题取一个任务；超时返回 None。

        :param topic: 消费的主题；默认 DEFAULT_TASK_QUEUE_TOPIC
        """
        t = self._normalize_topic(topic)
        with self._lock:
            q = self._ensure_queue_locked(t)
        try:
            task = q.get(timeout=timeout)
        except Empty:
            return None

        task_id = (task or {}).get(RESPONSE_ID)
        if task_id:
            with self._lock:
                self._enqueued_ids.discard((t, task_id))
        return task
