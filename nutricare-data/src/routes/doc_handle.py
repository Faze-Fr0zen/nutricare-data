"""
文档处理记录 API：对应 MongoDB 文档处理集合（所属工单、所属文档、处理结果、处理描述、处理人等）。
"""
from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from service import DocHandleService
from src.result import CommonCodes, Pages, Result

router = APIRouter(tags=["文档处理"])


def get_doc_handle_service(request: Request) -> DocHandleService:
    return request.app.state.doc_handle_service


class DocHandleCreateBody(BaseModel):
    ticket_id: str = Field(..., description="所属工单 ID")
    storage_subdir: str = Field(..., description="文档存储子目录，与文档元数据一致")
    relative_path: str = Field(..., description="文档相对路径，与文档元数据一致")
    process_result: str = Field(..., description="处理结果")
    process_description: str = Field(default="", description="处理描述")
    processor_name: str = Field(..., description="处理人姓名")
    processor_code: Optional[str] = Field(None, description="处理人账号/工号")


@router.post("/doc-handle")
async def create_doc_handle(
    body: DocHandleCreateBody,
    svc: DocHandleService = Depends(get_doc_handle_service),
):
    """新增一条文档处理记录。"""
    try:
        data = svc.create(
            body.ticket_id,
            body.storage_subdir,
            body.relative_path,
            body.process_result,
            body.process_description,
            body.processor_name,
            processor_code=body.processor_code,
        )
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except Exception as e:
        return Result.fail_message(f"创建文档处理记录失败: {e}").to_dict()


@router.get("/doc-handle/{record_id}")
async def get_doc_handle(
    record_id: str,
    svc: DocHandleService = Depends(get_doc_handle_service),
):
    """按 ID 查询单条文档处理记录。"""
    row = svc.get_one(record_id)
    if row is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "文档处理记录不存在"
        ).to_dict()
    return Result.succ(row).to_dict()


@router.get("/doc-handles")
async def list_doc_handles(
    svc: DocHandleService = Depends(get_doc_handle_service),
    ticket_id: Optional[str] = None,
    storage_subdir: Optional[str] = None,
    relative_path: Optional[str] = None,
    processor_code: Optional[str] = None,
    skip: int = 0,
    limit: int = 20,
):
    """
    分页查询文档处理记录；可按工单、文档定位键、处理人账号过滤。
    """
    try:
        total, rows = svc.list_records(
            ticket_id=ticket_id,
            storage_subdir=storage_subdir,
            relative_path=relative_path,
            processor_code=processor_code,
            skip=skip,
            limit=limit,
        )
        page_size = max(1, limit)
        page_num = (skip // page_size) + 1 if page_size else 1
        pages = Pages(page_num=page_num, page_size=page_size, total=total, rows=rows)
        return Result.succ(pages.to_dict()).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
