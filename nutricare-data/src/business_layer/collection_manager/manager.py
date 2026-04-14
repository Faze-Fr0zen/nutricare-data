# 采集管理器 - 任务开始/停止，具体任务由 collection_executor 在子线程中执行

import logging
from concurrent.futures import Future, ThreadPoolExecutor
import threading
import time
import uuid
from typing import Any, Optional

import config

from src.business_layer.collection_executor.executor import CollectionExecutor
from src.business_layer.task_queue import get_task_queue
from src.business_layer.thread_context import set_current_task
from src.constants import (
    RESPONSE_ID,
    SCRIPT_ARGS,
    SCRIPT_ID,
    SCRIPT_PATH,
    TASK_QUEUE_TOPIC_COLLECTION,
    TICKET_ID,
    TITLE,
)

logger = logging.getLogger(__name__)

# 全局单例（懒加载，线程安全）
_instance: Optional["CollectionManager"] = None
_instance_lock = threading.Lock()


def get_collection_manager() -> "CollectionManager":
    """获取采集管理器的全局唯一实例。"""
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = CollectionManager()
    return _instance


class CollectionManager:
    """采集管理器：负责任务的开始、停止；具体执行由 CollectionExecutor 在子线程中完成。"""
    """该类是线程安全的单例，通过 get_collection_manager() 获取实例。"""

    def __init__(self, executor: Optional[CollectionExecutor] = None) -> None:
        self._executor = executor or CollectionExecutor()
        self._lock = threading.Lock()
        # 采集任务并发上限：避免无限制创建线程/子进程打爆资源
        self._max_concurrent_tasks = max(
            1, int(getattr(config, "COLLECTION_MAX_CONCURRENT_TASKS", 4))
        )
        # 任务“接入上限”（运行 + 等待线程池取线程的排队），使用有界信号量限制积压。
        self._inflight_semaphore = threading.BoundedSemaphore(
            self._max_concurrent_tasks
        )
        self._pool = ThreadPoolExecutor(
            max_workers=self._max_concurrent_tasks, thread_name_prefix="collection"
        )
        self._futures: dict[str, Future[None]] = {}
        self._stop_events: dict[str, threading.Event] = {}
        self._task_queue = get_task_queue()
        self._consumer_stop_event = threading.Event()
        self._consumer_thread: Optional[threading.Thread] = None

    def enqueue_tickets(self, tickets: list[dict]) -> int:
        """将待执行工单放入采集主题队列。"""
        return self._task_queue.put_many(tickets, topic=TASK_QUEUE_TOPIC_COLLECTION)

    def start_queue_consumer(self) -> None:
        """启动任务队列消费者线程（重复启动会忽略）。"""
        if self._consumer_thread is not None and self._consumer_thread.is_alive():
            return
        self._consumer_stop_event.clear()
        self._consumer_thread = threading.Thread(
            target=self._consume_loop,
            name="collection-task-queue-consumer",
            daemon=True,
        )
        self._consumer_thread.start()
        logger.info("任务队列消费者已启动")

    def stop_queue_consumer(self) -> None:
        """停止任务队列消费者线程。"""
        self._consumer_stop_event.set()
        if self._consumer_thread is not None:
            self._consumer_thread.join(timeout=5)
            self._consumer_thread = None
        logger.info("任务队列消费者已停止")

    def start_tickets(self, tickets: list[dict]) -> int:
        """
        批量调度执行工单：对每个工单调用 start_task。每个任务实例使用唯一 task_id，
        避免同一工单并发多任务时冲突；script_path、script_id、script_args 等作为 task_params 传给执行器。

        :param tickets: 工单列表（含 id、script_path、script_args 等）
        :return: 实际成功启动的任务数量
        """
        started = 0
        for t in tickets:
            ticket_id = t.get(RESPONSE_ID)
            if not ticket_id:
                continue
            task_id = f"{uuid.uuid4().hex[:12]}"
            task_params = {
                k: t.get(k)
                for k in (TITLE, SCRIPT_ID, SCRIPT_PATH, SCRIPT_ARGS, TICKET_ID)
                if t.get(k) is not None
            }
            if TICKET_ID not in task_params:
                task_params[TICKET_ID] = ticket_id
            if self.start_task(task_id, task_params):
                started += 1
        return started

    def start_task(
        self,
        task_id: str,
        task_params: Optional[dict[str, Any]] = None,
    ) -> bool:
        """
        启动采集任务：使用线程池并发限制。

        :param task_id: 任务标识
        :param task_params: 可选任务参数
        :return: 是否成功启动（已存在同 id 任务则返回 False）
        """
        # 限制“接入/排队”数量，防止瞬时堆积到内存或导致线程池工作队列无限增长。
        if not self._inflight_semaphore.acquire(timeout=1.0):
            return False

        stop_event = threading.Event()
        try:
            with self._lock:
                if task_id in self._futures:
                    try:
                        self._inflight_semaphore.release()
                    except Exception:
                        pass
                    return False
                future = self._pool.submit(
                    self._run_in_thread, task_id, stop_event, task_params or {}
                )
                self._futures[task_id] = future
                self._stop_events[task_id] = stop_event

            future.add_done_callback(
                lambda f, tid=task_id: self._on_task_done(tid)
            )
            return True
        except Exception:
            # 若提交/注册过程失败且尚未建立回收回调，释放名额
            try:
                self._inflight_semaphore.release()
            except Exception:
                pass
            raise

    def stop_task(self, task_id: str) -> bool:
        """
        停止指定采集任务。

        :param task_id: 任务标识
        :return: 是否找到并发出停止信号（线程可能稍后才退出）
        """
        with self._lock:
            stop_event = self._stop_events.get(task_id)
            if stop_event is None:
                return False
            stop_event.set()
            return True

    def stop_all(self) -> None:
        """停止所有正在执行/排队的采集任务，并尽力等待其结束更新记录。"""
        with self._lock:
            task_ids = list(self._stop_events.keys())
            futures = {tid: self._futures.get(tid) for tid in task_ids}
            for tid in task_ids:
                ev = self._stop_events.get(tid)
                if ev is not None:
                    ev.set()

        # 有限等待：尽量让正在运行的 subprocess 收到 terminate 信号并写回执行记录
        for tid, fut in futures.items():
            if fut is None:
                continue
            try:
                fut.result(timeout=10)
            except Exception:
                pass

        # 关闭线程池：避免服务退出时留下工作线程
        try:
            self._pool.shutdown(wait=False, cancel_futures=False)
        except Exception:
            pass

    def is_running(self, task_id: str) -> bool:
        """判断指定任务是否仍在运行。"""
        with self._lock:
            fut = self._futures.get(task_id)
            if fut is None:
                return False
            return not fut.done()

    def join_task(self, task_id: str, timeout: Optional[float] = None) -> bool:
        """
        等待指定任务线程结束。

        :param task_id: 任务标识
        :param timeout: 等待秒数，None 表示一直等
        :return: 若任务存在且已结束返回 True，否则 False
        """
        with self._lock:
            fut = self._futures.get(task_id)
        if fut is None:
            return False
        try:
            fut.result(timeout=timeout)
        except Exception:
            return False
        return True

    def _run_in_thread(
        self,
        task_id: str,
        stop_event: threading.Event,
        task_params: dict[str, Any],
    ) -> None:
        """线程池工作线程入口：设置当前线程的 ticket_id/task_id 并调用执行器。"""
        set_current_task(task_id, task_params.get(TICKET_ID))
        self._executor.run(task_id, stop_event, task_params)

    def _on_task_done(self, task_id: str) -> None:
        """任务完成后的清理：释放信号量并移除状态映射。"""
        with self._lock:
            self._futures.pop(task_id, None)
            self._stop_events.pop(task_id, None)
        try:
            self._inflight_semaphore.release()
        except Exception:
            pass

    def _consume_loop(self) -> None:
        """持续从队列拉取任务并交由执行器执行。"""
        while not self._consumer_stop_event.is_set():
            task = self._task_queue.get(
                topic=TASK_QUEUE_TOPIC_COLLECTION,
                timeout=1.0,
            )
            if not task:
                continue
            started = self.start_tickets([task])
            if started <= 0:
                # 达到并发/排队上限：将任务放回队列，稍后再试
                try:
                    self._task_queue.put_many([task], topic=TASK_QUEUE_TOPIC_COLLECTION)
                except Exception:
                    pass
                time.sleep(0.2)
