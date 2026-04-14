"""
nutricare-data 对外入口
使用 FastAPI 暴露 API，具体调用逻辑在 service 中实现。
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

import config

# 统一日志输出：写日志文件并按天滚动
from src.logging_config import setup_logging

setup_logging()
from routes.accounts import router as account_router
from routes.doc_handle import router as doc_handle_router
from routes.doc_metadata import router as doc_metadata_router
from routes.document_upload import router as document_upload_router
from routes.execution_records import router as execution_record_router
from routes.packages import router as package_router
from routes.permissions import router as permission_router
from routes.roles import router as role_router
from routes.statistics import router as statistics_router
from routes.tickets import router as ticket_router
from service import (
    AccountService,
    DocFingerprintService,
    DocHandleService,
    DocumentUploadService,
    DocMetadataService,
    ExecutionRecordService,
    IN_PROGRESS_STATUS,
    PackagService,
    PermissionService,
    RoleService,
    TicketService,
)
from src.constants import RESPONSE_ID, STATUS
from src.business_layer.collection_manager import (
    DEFAULT_INTERVAL_SECONDS,
    PendingTaskScheduler,
    get_collection_manager,
)
from src.business_layer.de_weight import get_invoking_khash

from src.data_layer.mongodb.indexes import ensure_mongo_indexes


def _on_doc_dedup_pending(metas: list) -> None:
    """定时发现待建指纹的文档元数据时，写入「文档去重」主题队列。"""
    if not metas:
        return
    k = get_invoking_khash()
    for m in metas:
        k.put_doc_dedup_task(m)


def _on_pending_tasks_found(tasks: list, ticket_service: TicketService) -> None:
    """
    发现待执行工单时，仅将首次执行的 waiting 工单切为 in_progress 并入队。
    """
    ready_tasks: list = []
    for task in tasks:
        ticket_id = task.get(RESPONSE_ID)
        if not ticket_id:
            continue
        if ticket_service.mark_ticket_in_progress_if_waiting(ticket_id):
            task[STATUS] = IN_PROGRESS_STATUS
        ready_tasks.append(task)
    if ready_tasks:
        get_collection_manager().enqueue_tickets(ready_tasks)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：启动时启动待执行任务定时器，关闭时停止。"""
    # 启动即确保 MongoDB 索引/唯一约束已创建
    ensure_mongo_indexes()

    ticket_service = app.state.ticket_service
    collection_manager = get_collection_manager()
    collection_manager.start_queue_consumer()
    invoking_khash = get_invoking_khash()
    invoking_khash.start_doc_dedup_consumer()
    scheduler = PendingTaskScheduler(
        get_pending_tasks=ticket_service.list_tickets_to_execute,
        interval_seconds=DEFAULT_INTERVAL_SECONDS,
        on_tasks_found=lambda tasks: _on_pending_tasks_found(tasks, ticket_service),
    )
    scheduler.start()
    doc_fp = app.state.doc_fingerprint_service
    doc_dedup_scheduler = PendingTaskScheduler(
        get_pending_tasks=doc_fp.list_pending_doc_dedup_metadata,
        interval_seconds=DEFAULT_INTERVAL_SECONDS,
        on_tasks_found=_on_doc_dedup_pending,
    )
    doc_dedup_scheduler.start()
    try:
        yield
    finally:
        # 停止调度/消费者，避免关闭期间继续投递任务
        doc_dedup_scheduler.stop()
        scheduler.stop()
        invoking_khash.stop_doc_dedup_consumer()
        collection_manager.stop_queue_consumer()
        # 停止正在执行的采集线程，并尽力让其写回 execution_record 状态
        collection_manager.stop_all()


app = FastAPI(
    title=config.APP_NAME,
    description=config.APP_DESCRIPTION,
    version=config.APP_VERSION,
    debug=config.DEBUG,
    lifespan=lifespan,
)

app.state.account_service = AccountService()
app.state.packag_service = PackagService()
app.state.permission_service = PermissionService()
app.state.role_service = RoleService()
app.state.execution_record_service = ExecutionRecordService()
app.state.ticket_service = TicketService(
    execution_record_service=app.state.execution_record_service,
)
app.state.doc_metadata_service = DocMetadataService()
app.state.doc_handle_service = DocHandleService()
app.state.doc_fingerprint_service = DocFingerprintService()
app.state.document_upload_service = DocumentUploadService()
app.include_router(account_router)
app.include_router(package_router)
app.include_router(document_upload_router)
app.include_router(permission_router)
app.include_router(role_router)
app.include_router(ticket_router)
app.include_router(statistics_router)
app.include_router(doc_metadata_router)
app.include_router(doc_handle_router)
app.include_router(execution_record_router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host=config.HOST,
        port=config.PORT,
        reload=config.DEBUG,
        log_config=None,
        access_log=True,
    )
