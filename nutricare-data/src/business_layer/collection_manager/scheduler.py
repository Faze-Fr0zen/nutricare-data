# 定时器：每隔一定时间检查是否存在等待执行的任务

import logging
import threading
from typing import Callable

logger = logging.getLogger(__name__)

# 默认间隔 1 分钟（秒）
DEFAULT_INTERVAL_SECONDS = 1 * 60


class PendingTaskScheduler:
    """
    定时检查是否有待执行任务（如：状态为 waiting 且第一次执行时间已过的工单）。
    在后台线程中按固定间隔调用 get_pending_tasks，若返回非空且提供了 on_tasks_found 则回调。
    """

    def __init__(
        self,
        get_pending_tasks: Callable[[], list],
        interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
        on_tasks_found: Callable[[list], None] | None = None,
    ) -> None:
        """
        :param get_pending_tasks: 无参可调用对象，返回待执行任务列表（如工单列表）
        :param interval_seconds: 检查间隔（秒），默认 10 分钟
        :param on_tasks_found: 当存在待执行任务时调用的回调，参数为任务列表；None 则仅打日志
        """
        self._get_pending_tasks = get_pending_tasks
        self._interval = max(1.0, float(interval_seconds))
        self._on_tasks_found = on_tasks_found
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """启动定时检查线程（重复调用 start 时，若已在运行则忽略）。"""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name="pending-task-scheduler",
            daemon=True,
        )
        self._thread.start()
        logger.info("待执行任务定时器已启动，间隔 %.0f 秒", self._interval)

    def stop(self) -> None:
        """停止定时检查线程。"""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=self._interval + 5)
            self._thread = None
        logger.info("待执行任务定时器已停止")

    def _run_loop(self) -> None:
        while True:
            try:
                tasks = self._get_pending_tasks()
                if tasks:
                    if self._on_tasks_found is not None:
                        self._on_tasks_found(tasks)
                    else:
                        logger.info("发现 %d 个待执行任务", len(tasks))
            except Exception as e:
                logger.exception("检查待执行任务时出错: %s", e)
            # 先执行一次检查，再按间隔等待；若等待期间收到停止信号则退出
            if self._stop_event.wait(timeout=self._interval):
                break
