"""
角色相关 API 路由（含给角色赋权：设置角色拥有的权限）。接口统一使用 Result 封装返回。
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from service import RoleService
from src.result import CommonCodes, Result

router = APIRouter(tags=["角色"])


class RoleCreate(BaseModel):
    """创建角色的请求体（编码由系统 UUID 自动生成）"""
    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = "active"  # active, inactive
    sort_order: Optional[int] = 0  # 排序，数字越小越靠前
    permission_ids: Optional[List[str]] = None


class RoleUpdate(BaseModel):
    """更新角色的请求体"""
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None
    sort_order: Optional[int] = None  # 排序，数字越小越靠前


class RolePermissionsSet(BaseModel):
    """给角色赋权（设置权限列表）的请求体"""
    permission_ids: List[str]


def get_role_service(request: Request) -> RoleService:
    return request.app.state.role_service


@router.post("/role")
async def create_role(
    body: RoleCreate,
    role_service: RoleService = Depends(get_role_service),
):
    """创建角色。编码由系统 UUID 自动生成。可传 permission_ids 初始赋权。"""
    try:
        data = role_service.create_role(body.model_dump())
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except Exception as e:
        return Result.fail_message(f"创建角色失败: {e}").to_dict()


@router.get("/role/code/{code}")
async def get_role_by_code(
    code: str,
    role_service: RoleService = Depends(get_role_service),
):
    """根据编码查询角色。（须放在 /role/{id} 前）"""
    result = role_service.get_role_by_code(code)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "角色不存在"
        ).to_dict()
    return Result.succ(result).to_dict()


@router.get("/role/{role_id}")
async def get_role(
    role_id: str,
    role_service: RoleService = Depends(get_role_service),
):
    """根据 ID 查询角色。"""
    result = role_service.get_role(role_id)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "角色不存在"
        ).to_dict()
    return Result.succ(result).to_dict()


@router.get("/role/{role_id}/permissions")
async def get_role_permissions(
    role_id: str,
    role_service: RoleService = Depends(get_role_service),
):
    """查询角色拥有的权限列表（赋权结果）。"""
    items = role_service.get_role_permissions(role_id)
    if items is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "角色不存在"
        ).to_dict()
    return Result.succ({"items": items or []}).to_dict()


@router.put("/role/{role_id}/permissions")
async def set_role_permissions(
    role_id: str,
    body: RolePermissionsSet,
    role_service: RoleService = Depends(get_role_service),
):
    """赋权：设置角色拥有的权限列表（覆盖原列表）。"""
    result = role_service.set_role_permissions(role_id, body.permission_ids)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "角色不存在"
        ).to_dict()
    return Result.succ(result).to_dict()


@router.get("/roles")
async def list_roles(
    role_service: RoleService = Depends(get_role_service),
    status: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
):
    """分页查询角色列表，支持按状态过滤。"""
    try:
        data = role_service.list_roles(status=status, skip=skip, limit=limit)
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()


@router.put("/role/{role_id}")
async def update_role(
    role_id: str,
    body: RoleUpdate,
    role_service: RoleService = Depends(get_role_service),
):
    """更新角色（不包含权限列表，权限用 PUT /role/{id}/permissions）。"""
    try:
        result = role_service.update_role(role_id, body.model_dump(exclude_unset=True))
        if result is None:
            return Result.fail(
                CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "角色不存在"
            ).to_dict()
        return Result.succ(result).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except Exception as e:
        return Result.fail_message(f"更新角色失败: {e}").to_dict()


@router.delete("/role/{role_id}")
async def delete_role(
    role_id: str,
    role_service: RoleService = Depends(get_role_service),
):
    """删除角色。"""
    success = role_service.delete_role(role_id)
    if not success:
        return Result.fail_message("角色不存在或删除失败").to_dict()
    return Result.succ().to_dict()
