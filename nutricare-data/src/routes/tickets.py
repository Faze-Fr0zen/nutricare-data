"""
工单相关 API 路由。接口统一使用 Result 封装返回。
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from service import TicketService
from src.constants import ExecutionFrequencyType
from src.result import CommonCodes, Result

router = APIRouter(tags=["工单"])


class TicketCreate(BaseModel):
    """提交工单的请求体"""
    title: str  # 题目
    description: Optional[str] = ""  # 描述，可为空
    creator_name: Optional[str] = None  # 创建人姓名
    creator_code: Optional[str] = None  # 创建人编码
    category: Optional[str] = None  # 分类
    script_id: Optional[str] = None  # 脚本 ID
    script_path: Optional[str] = None  # 脚本路径
    script_args: Optional[str] = None  # 脚本参数
    scheduled_at: Optional[datetime] = None  # 第一次执行时间（ISO 8601）
    execution_frequency: Optional[ExecutionFrequencyType] = None  # 执行频次


class TicketUpdate(BaseModel):
    """更新工单的请求体"""
    title: Optional[str] = None
    description: Optional[str] = None
    creator_name: Optional[str] = None
    creator_code: Optional[str] = None
    status: Optional[str] = None  # waiting, in_progress, resolved, closed
    category: Optional[str] = None
    script_id: Optional[str] = None
    script_path: Optional[str] = None
    script_args: Optional[str] = None
    scheduled_at: Optional[datetime] = None  # 第一次执行时间（ISO 8601）
    execution_frequency: Optional[ExecutionFrequencyType] = None


def get_ticket_service(request: Request) -> TicketService:
    """从 app.state 获取工单服务（由 main 注入）。"""
    return request.app.state.ticket_service


@router.post("/ticket")
async def create_ticket(
    ticket: TicketCreate,
    ticket_service: TicketService = Depends(get_ticket_service),
):
    """
    提交工单。创建新工单并保存到 MongoDB。
    """
    try:
        data = ticket_service.create_ticket(ticket.model_dump())
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except Exception as e:
        return Result.fail_message(f"创建工单失败: {e}").to_dict()


@router.get("/ticket/{ticket_id}")
async def get_ticket(
    ticket_id: str,
    ticket_service: TicketService = Depends(get_ticket_service),
):
    """
    查询单个工单。
    """
    result = ticket_service.get_ticket(ticket_id)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "工单不存在"
        ).to_dict()
    return Result.succ(result).to_dict()


@router.get("/tickets")
async def list_tickets(
    ticket_service: TicketService = Depends(get_ticket_service),
    status: Optional[str] = None,
    skip: int = 0,
    limit: int = 20,
):
    """
    查询工单列表，支持按状态过滤、分页。
    """
    data = ticket_service.list_tickets(status=status, skip=skip, limit=limit)
    return Result.succ(data).to_dict()


@router.put("/ticket/{ticket_id}")
async def update_ticket(
    ticket_id: str,
    ticket: TicketUpdate,
    ticket_service: TicketService = Depends(get_ticket_service),
):
    """
    更新工单。
    """
    try:
        result = ticket_service.update_ticket(
            ticket_id, ticket.model_dump(exclude_unset=True)
        )
        if result is None:
            return Result.fail(
                CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "工单不存在"
            ).to_dict()
        return Result.succ(result).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except Exception as e:
        return Result.fail_message(f"更新工单失败: {e}").to_dict()


@router.delete("/ticket/{ticket_id}")
async def delete_ticket(
    ticket_id: str,
    ticket_service: TicketService = Depends(get_ticket_service),
):
    """
    删除工单。
    """
    success = ticket_service.delete_ticket(ticket_id)
    if not success:
        return Result.fail_message("工单不存在或删除失败").to_dict()
    return Result.succ().to_dict()
