"""
代码包上传相关 API 路由。接口统一使用 Result 封装返回。
"""
from fastapi import APIRouter, Depends, File, Request, UploadFile

from service import PackagService
from src.result import CommonCodes, Result

router = APIRouter(prefix="/upload", tags=["上传"])


def get_packag_service(request: Request) -> PackagService:
    """从 app.state 获取包服务（由 main 注入）。"""
    return request.app.state.packag_service


@router.post("/package")
async def upload_package(
    file: UploadFile = File(...),
    _service: PackagService = Depends(get_packag_service),
):
    """
    上传代码包。保存到 config.LOCAL_STORAGE_PATH/packages/
    """
    contents = await file.read()
    try:
        data = _service.upload_package(file.filename or "", contents)
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except OSError as e:
        return Result.fail_message(f"写入失败: {e}").to_dict()


@router.delete("/package/{package_id}")
async def delete_package(
    package_id: str,
    _service: PackagService = Depends(get_packag_service),
):
    """
    删除代码包。按 id 删除本地文件与 MongoDB 记录。
    """
    try:
        ok = _service.delete_package(package_id)
        if not ok:
            return Result.fail(
                CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code,
                "代码包不存在或已删除",
            ).to_dict()
        return Result.succ().to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
