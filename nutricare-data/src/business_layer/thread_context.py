# 采集任务线程本地上下文：在具体执行的子线程中存储 task_id / ticket_id，供同进程内代码或子进程（通过环境变量）使用

import threading
from typing import Optional

_thread_ctx = threading.local()


def set_current_task(task_id: str, ticket_id: str) -> None:
    """在当前线程中设置当前采集任务的 task_id 与 ticket_id（由采集管理器在子线程入口调用）。"""
    _thread_ctx.task_id = task_id
    _thread_ctx.ticket_id = ticket_id


def get_current_task_id() -> Optional[str]:
    """获取当前线程对应的采集任务 task_id；非采集线程或未设置时返回 None。"""
    return getattr(_thread_ctx, "task_id", None)


def get_current_ticket_id() -> Optional[str]:
    """获取当前线程对应的工单 ticket_id；非采集线程或未设置时返回 None。"""
    return getattr(_thread_ctx, "ticket_id", None)
