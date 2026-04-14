"""
权限相关 API 路由。接口统一使用 Result 封装返回。
"""
from typing import Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from service import PermissionService
from src.result import CommonCodes, Result

router = APIRouter(tags=["权限"])


class PermissionCreate(BaseModel):
    """创建权限的请求体（编码由系统 UUID 自动生成）"""
    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = "active"  # active, inactive
    parent_id: Optional[str] = None  # 父权限 ID，空为顶级
    sort_order: Optional[int] = None  # 排序，数字越小越靠前


class PermissionUpdate(BaseModel):
    """更新权限的请求体"""
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    parent_id: Optional[str] = None  # 父权限 ID，空为顶级
    sort_order: Optional[int] = None  # 排序，数字越小越靠前


def get_permission_service(request: Request) -> PermissionService:
    return request.app.state.permission_service


@router.post("/permission")
async def create_permission(
    body: PermissionCreate,
    permission_service: PermissionService = Depends(get_permission_service),
):
    """创建权限。编码由系统 UUID 自动生成。"""
    try:
        data = permission_service.create_permission(body.model_dump())
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except Exception as e:
        return Result.fail_message(f"创建权限失败: {e}").to_dict()


@router.get("/permission/code/{code}")
async def get_permission_by_code(
    code: str,
    permission_service: PermissionService = Depends(get_permission_service),
):
    """根据编码查询权限。（须放在 /permission/{id} 前）"""
    result = permission_service.get_permission_by_code(code)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "权限不存在"
        ).to_dict()
    return Result.succ(result).to_dict()


@router.get("/permission/{permission_id}/children")
async def get_permission_children(
    permission_id: str,
    permission_service: PermissionService = Depends(get_permission_service),
):
    """查询某权限的直接子权限列表（父子级关系）。须放在 /permission/{id} 前以免被误匹配。"""
    items = permission_service.get_children(permission_id)
    return Result.succ({"items": items}).to_dict()


@router.get("/permission/{permission_id}")
async def get_permission(
    permission_id: str,
    permission_service: PermissionService = Depends(get_permission_service),
):
    """根据 ID 查询权限。"""
    result = permission_service.get_permission(permission_id)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "权限不存在"
        ).to_dict()
    return Result.succ(result).to_dict()


@router.get("/permissions")
async def list_permissions(
    permission_service: PermissionService = Depends(get_permission_service),
    status: Optional[str] = None,
    parent_id: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
):
    """分页查询权限列表，支持按状态、父级过滤。parent_id 为空或 root 表示仅查顶级。"""
    try:
        data = permission_service.list_permissions(
            status=status, parent_id=parent_id, skip=skip, limit=limit
        )
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()


@router.put("/permission/{permission_id}")
async def update_permission(
    permission_id: str,
    body: PermissionUpdate,
    permission_service: PermissionService = Depends(get_permission_service),
):
    """更新权限。"""
    try:
        result = permission_service.update_permission(
            permission_id, body.model_dump(exclude_unset=True)
        )
        if result is None:
            return Result.fail(
                CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "权限不存在"
            ).to_dict()
        return Result.succ(result).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except Exception as e:
        return Result.fail_message(f"更新权限失败: {e}").to_dict()


@router.delete("/permission/{permission_id}")
async def delete_permission(
    permission_id: str,
    permission_service: PermissionService = Depends(get_permission_service),
):
    """删除权限。"""
    success = permission_service.delete_permission(permission_id)
    if not success:
        return Result.fail_message("权限不存在或删除失败").to_dict()
    return Result.succ().to_dict()
