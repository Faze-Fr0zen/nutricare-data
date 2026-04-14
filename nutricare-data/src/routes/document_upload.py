"""
资料文件上传 API：multipart 写入配置的资料库目录（LOCAL_STORAGE_PATH + DOCUMENTS_DIR）。
"""
from fastapi import APIRouter, Depends, File, Form, Request, UploadFile

from service import DocumentUploadService
from src.result import CommonCodes, Result

router = APIRouter(prefix="/upload", tags=["上传"])


def get_document_upload_service(request: Request) -> DocumentUploadService:
    return request.app.state.document_upload_service


@router.post("/document")
async def upload_document(
    file: UploadFile = File(..., description="上传文件"),
    storage_subdir: str = Form(
        "",
        description="资料库内子目录，与文档元数据 storage_subdir 一致；可选",
    ),
    svc: DocumentUploadService = Depends(get_document_upload_service),
):
    """上传资料文件，保存到 DOCUMENTS_DIR（相对 LOCAL_STORAGE_PATH 的资料根目录）下。"""
    contents = await file.read()
    try:
        data = svc.save(file.filename or "", contents, storage_subdir=storage_subdir)
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except OSError as e:
        return Result.fail_message(f"写入失败: {e}").to_dict()
