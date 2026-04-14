"""
采集执行记录查询 API 路由。接口统一使用 Result 封装返回。
"""
from typing import Optional

from fastapi import APIRouter, Depends, Request

from service import ExecutionRecordService
from src.result import CommonCodes, Pages, Result

router = APIRouter(tags=["采集执行记录"])


def get_execution_record_service(request: Request) -> ExecutionRecordService:
    """从 app.state 获取执行记录服务（由 main 注入）。"""
    return request.app.state.execution_record_service


@router.get("/execution-record/{record_id}")
async def get_execution_record(
    record_id: str,
    execution_record_service: ExecutionRecordService = Depends(get_execution_record_service),
):
    """
    查询单条采集执行记录。
    """
    result = execution_record_service.get_record(record_id)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "执行记录不存在"
        ).to_dict()
    return Result.succ(result).to_dict()


@router.post("/execution-record/{record_id}/stop")
async def stop_execution_task(
    record_id: str,
    execution_record_service: ExecutionRecordService = Depends(get_execution_record_service),
):
    """
    停止该条执行记录对应的采集任务。
    仅对状态为进行中的记录有效，发出停止信号后执行器会在当前步骤结束后退出并更新记录状态。
    """
    result = execution_record_service.stop_task_by_record_id(record_id)
    if not result["stopped"]:
        return Result.fail_message(result["message"]).to_dict()
    return Result.succ({"task_id": result["task_id"], "message": result["message"]}).to_dict()


@router.get("/execution-records")
async def list_execution_records(
    execution_record_service: ExecutionRecordService = Depends(get_execution_record_service),
    ticket_id: Optional[str] = None,
    status: Optional[str] = None,
    skip: int = 0,
    limit: int = 20,
):
    """
    查询采集执行记录列表，支持按工单和状态过滤、分页。
    返回 Pages 结构：pageNum、pageSize、total、rows。
    """
    try:
        total, rows = execution_record_service.list_records(
            ticket_id=ticket_id,
            status=status,
            skip=skip,
            limit=limit,
        )
        page_size = max(1, limit)
        page_num = (skip // page_size) + 1 if page_size else 1
        pages = Pages(page_num=page_num, page_size=page_size, total=total, rows=rows)
        return Result.succ(pages.to_dict()).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()


@router.get("/execution-records/statistics")
async def count_execution_records(
    execution_record_service: ExecutionRecordService = Depends(get_execution_record_service),
    ticket_id: Optional[str] = None,
    status: Optional[str] = None,
):
    """
    统计工单执行次数，支持按工单和状态过滤。
    """
    try:
        data = execution_record_service.count_records_by_ticket(
            ticket_id=ticket_id,
            status=status,
        )
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
