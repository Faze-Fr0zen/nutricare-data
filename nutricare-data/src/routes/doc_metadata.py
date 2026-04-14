"""
文档元数据 API 路由。唯一键为 storage_subdir + relative_path，接口统一使用 Result 封装返回。
"""
from typing import Any, Optional
import os

from fastapi import APIRouter, Depends, Request, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from service import DocFingerprintService, DocHandleService, DocMetadataService
from src.result import CommonCodes, Pages, Result

router = APIRouter(tags=["文档元数据"])


def _resolve_doc_abs_path(metadata: dict[str, Any]) -> str:
    """
    仅使用元数据中的 absolute_path。
    """
    absolute_path = str((metadata or {}).get("absolute_path") or "").strip()
    return os.path.normpath(absolute_path) if absolute_path else ""


class DocMetadataUpsertBody(BaseModel):
    """文档元数据 upsert 请求体（唯一键必填，其余可选）。"""
    storage_subdir: str
    relative_path: str
    title: Optional[str] = None
    ticket_id: Optional[str] = None
    task_id: Optional[str] = None
    absolute_path: Optional[str] = None
    size: Optional[int] = None
    md5: Optional[str] = None
    file_type: Optional[str] = None
    status: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None


def get_doc_metadata_service(request: Request) -> DocMetadataService:
    """从 app.state 获取文档元数据服务（由 main 注入）。"""
    return request.app.state.doc_metadata_service


def get_doc_handle_service(request: Request) -> DocHandleService:
    return request.app.state.doc_handle_service


def get_doc_fingerprint_service(request: Request) -> DocFingerprintService:
    return request.app.state.doc_fingerprint_service


@router.put("/doc-metadata")
async def upsert_doc_metadata(
    body: DocMetadataUpsertBody,
    doc_metadata_service: DocMetadataService = Depends(get_doc_metadata_service),
):
    """
    按 storage_subdir + relative_path 插入或更新一条文档元数据。
    """
    try:
        data = doc_metadata_service.upsert(
            body.storage_subdir,
            body.relative_path,
            title=body.title,
            ticket_id=body.ticket_id,
            task_id=body.task_id,
            absolute_path=body.absolute_path,
            size=body.size,
            md5=body.md5,
            file_type=body.file_type,
            status=body.status,
            metadata=body.metadata,
        )
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except Exception as e:
        return Result.fail_message(f"文档元数据 upsert 失败: {e}").to_dict()


@router.get("/doc-metadata/by-key")
async def get_doc_metadata(
    storage_subdir: str,
    relative_path: str,
    doc_metadata_service: DocMetadataService = Depends(get_doc_metadata_service),
):
    """
    根据 storage_subdir + relative_path 查询单条文档元数据。
    """
    result = doc_metadata_service.get_one(storage_subdir, relative_path)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "文档元数据不存在"
        ).to_dict()
    return Result.succ(result).to_dict()


@router.get("/doc-metadata")
async def list_doc_metadata(
    doc_metadata_service: DocMetadataService = Depends(get_doc_metadata_service),
    doc_handle_service: DocHandleService = Depends(get_doc_handle_service),
    doc_fingerprint_service: DocFingerprintService = Depends(get_doc_fingerprint_service),
    ticket_id: Optional[str] = None,
    task_id: Optional[str] = None,
    status: Optional[str] = None,
    storage_subdir: Optional[str] = None,
    process_result: Optional[str] = None,
    skip: int = 0,
    limit: int = 20,
):
    """
    查询文档元数据列表，支持按 ticket_id、task_id、status、storage_subdir、process_result 过滤与分页。
    process_result：仅保留最新处理记录的 process_result 等于该值的文档。
    每条 row 附带 latest_doc_handle：该文档最新一条处理记录（无记录时为 null）。
    每条 row 附带 similar_matches：doc_hash.khash_comparator.similar_matches 列表（每项为 doc_id、similarity_percent 与对方元数据字段平铺；无则为 []）。
    返回 Pages 结构：pageNum、pageSize、total、rows。
    """
    try:
        total, rows = doc_metadata_service.list_metadata(
            ticket_id=ticket_id,
            task_id=task_id,
            status=status,
            storage_subdir=storage_subdir,
            skip=skip,
            limit=limit,
            process_result=process_result,
            doc_handle_service=doc_handle_service,
            doc_fingerprint_service=doc_fingerprint_service,
        )
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()

    page_size = max(1, limit)
    page_num = (skip // page_size) + 1 if page_size else 1
    pages = Pages(page_num=page_num, page_size=page_size, total=total, rows=rows)
    return Result.succ(pages.to_dict()).to_dict()


@router.get("/doc-metadata/statistics")
async def count_doc_metadata_by_ticket(
    doc_metadata_service: DocMetadataService = Depends(get_doc_metadata_service),
    status: Optional[str] = None,
    storage_subdir: Optional[str] = None,
):
    """
    以工单为单位统计文档数量。
    """
    data = doc_metadata_service.count_by_ticket(
        status=status,
        storage_subdir=storage_subdir,
    )
    return Result.succ(data).to_dict()


@router.delete("/doc-metadata/by-key")
async def delete_doc_metadata(
    storage_subdir: str,
    relative_path: str,
    doc_metadata_service: DocMetadataService = Depends(get_doc_metadata_service),
):
    """
    按 storage_subdir + relative_path 删除一条文档元数据。
    """
    success = doc_metadata_service.delete_one(storage_subdir, relative_path)
    if not success:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "文档元数据不存在或已删除"
        ).to_dict()
    return Result.succ().to_dict()


@router.get("/doc-metadata/url")
async def get_doc_url(
    storage_subdir: str,
    relative_path: str,
    doc_metadata_service: DocMetadataService = Depends(get_doc_metadata_service),
):
    """
    根据 storage_subdir + relative_path 查询文档在本地资料库中的访问 URL（路径）。
    先校验文档元数据是否存在，再返回元数据 absolute_path 字段。
    """
    # 先确保文档元数据存在
    metadata = doc_metadata_service.get_one(storage_subdir, relative_path)
    if metadata is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "文档元数据不存在"
        ).to_dict()

    abs_path = _resolve_doc_abs_path(metadata)
    if not abs_path:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "文档文件路径不存在"
        ).to_dict()

    return Result.succ({"url": abs_path}).to_dict()


@router.get("/doc-metadata/download")
async def download_doc_file(
    id: str,
    doc_metadata_service: DocMetadataService = Depends(get_doc_metadata_service),
):
    """
    根据文档元数据 id 下载文档文件。
    前置校验文档元数据是否存在；文件路径仅取 absolute_path 字段。
    """
    # 校验元数据是否存在
    metadata = doc_metadata_service.get_by_id(id)
    if metadata is None:
        raise HTTPException(status_code=404, detail="文档元数据不存在")

    abs_path = _resolve_doc_abs_path(metadata)
    if not abs_path:
        raise HTTPException(status_code=404, detail="文档文件路径不存在")
    if not os.path.exists(abs_path):
        raise HTTPException(status_code=404, detail="文档文件不存在")

    filename = os.path.basename(abs_path)
    return FileResponse(
        abs_path,
        filename=filename,
        media_type="application/octet-stream",
    )
