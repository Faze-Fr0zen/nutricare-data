"""
统计相关 API：为前端图表（如 ECharts）提供聚合数据。
"""
from typing import Optional

from fastapi import APIRouter, Depends, Request

from service import DocMetadataService
from src.result import CommonCodes, Result

router = APIRouter(tags=["统计"])


def get_doc_metadata_service(request: Request) -> DocMetadataService:
    return request.app.state.doc_metadata_service


@router.get("/statistics/doc-metadata-by-ticket-category")
async def doc_metadata_by_ticket_category(
    doc_metadata_service: DocMetadataService = Depends(get_doc_metadata_service),
    status: Optional[str] = None,
    storage_subdir: Optional[str] = None,
):
    """
    按工单分类统计该分类下文档元数据条数（采集/下载的数据量，通过 ticket_id 归属工单分类）。
    仅关联未逻辑删除的工单；无匹配工单的文档计入「未关联工单」。
    返回 categories / counts 同长度数组，便于柱状图：xAxis.data = categories，series[0].data = counts。
    """
    try:
        data = doc_metadata_service.count_by_ticket_category(
            status=status,
            storage_subdir=storage_subdir,
        )
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
