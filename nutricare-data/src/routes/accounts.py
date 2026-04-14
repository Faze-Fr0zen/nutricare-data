"""
账户相关 API 路由（含赋权：给账户分配角色、查询账户权限）。接口统一使用 Result 封装返回。
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from service import AccountService
from src.result import CommonCodes, Result

router = APIRouter(tags=["账户"])


class AccountCreate(BaseModel):
    """创建账户的请求体"""
    username: str
    password: Optional[str] = None  # 可选，设置后可用于登录
    display_name: Optional[str] = None
    phone: Optional[str] = None
    status: Optional[str] = "active"  # active, inactive


class AccountUpdate(BaseModel):
    """更新账户的请求体"""
    username: Optional[str] = None
    display_name: Optional[str] = None
    phone: Optional[str] = None
    status: Optional[str] = None


class AccountRolesSet(BaseModel):
    """赋权：给账户分配角色的请求体"""
    role_ids: List[str]


class LoginRequest(BaseModel):
    """登录请求体"""
    username: str
    password: str


class LogoutRequest(BaseModel):
    """登出请求体"""
    token: str


def get_account_service(request: Request) -> AccountService:
    """从 app.state 获取账户服务（由 main 注入）。"""
    return request.app.state.account_service


@router.post("/account/login")
async def login(
    body: LoginRequest,
    account_service: AccountService = Depends(get_account_service),
):
    """登录：校验用户名与密码，返回 token 及账户信息。"""
    try:
        data = account_service.login(body.username, body.password)
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail_message(str(e)).to_dict()
    except Exception as e:
        return Result.fail_message(f"登录失败: {e}").to_dict()


@router.post("/account/logout")
async def logout(
    body: LogoutRequest,
    account_service: AccountService = Depends(get_account_service),
):
    """登出：使当前会话失效（服务端删除 token）。"""
    success = account_service.logout(body.token)
    return Result.succ(
        {"message": "登出成功" if success else "会话已失效或不存在"}
    ).to_dict()


@router.post("/account")
async def create_account(
    account: AccountCreate,
    account_service: AccountService = Depends(get_account_service),
):
    """
    创建账户。用户名不可重复。
    """
    try:
        data = account_service.create_account(account.model_dump())
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except Exception as e:
        return Result.fail_message(f"创建账户失败: {e}").to_dict()


@router.get("/account/username/{username}")
async def get_account_by_username(
    username: str,
    account_service: AccountService = Depends(get_account_service),
):
    """
    根据用户名查询单个账户。（须放在 /account/{account_id} 前以免被误匹配）
    """
    result = account_service.get_account_by_username(username)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "账户不存在"
        ).to_dict()
    return Result.succ(result).to_dict()


@router.get("/account/{account_id}")
async def get_account(
    account_id: str,
    account_service: AccountService = Depends(get_account_service),
):
    """
    根据 ID 查询单个账户。
    """
    result = account_service.get_account(account_id)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "账户不存在"
        ).to_dict()
    return Result.succ(result).to_dict()


@router.get("/account/{account_id}/roles")
async def get_account_roles(
    account_id: str,
    account_service: AccountService = Depends(get_account_service),
):
    """赋权查询：账户拥有的角色列表。"""
    result = account_service.get_account(account_id)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "账户不存在"
        ).to_dict()
    return Result.succ({"items": account_service.get_account_roles(account_id)}).to_dict()


@router.get("/account/{account_id}/permissions")
async def get_account_permissions(
    account_id: str,
    account_service: AccountService = Depends(get_account_service),
):
    """赋权查询：账户拥有的权限列表（由其所有角色的权限合并去重）。"""
    result = account_service.get_account(account_id)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "账户不存在"
        ).to_dict()
    return Result.succ(
        {"items": account_service.get_account_permissions(account_id)}
    ).to_dict()


@router.put("/account/{account_id}/roles")
async def set_account_roles(
    account_id: str,
    body: AccountRolesSet,
    account_service: AccountService = Depends(get_account_service),
):
    """赋权：给账户分配角色列表（覆盖原列表）。"""
    result = account_service.set_account_roles(account_id, body.role_ids)
    if result is None:
        return Result.fail(
            CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "账户不存在"
        ).to_dict()
    return Result.succ(result).to_dict()


@router.get("/accounts")
async def list_accounts(
    account_service: AccountService = Depends(get_account_service),
    status: Optional[str] = None,
    skip: int = 0,
    limit: int = 20,
):
    """
    查询账户列表，支持按状态过滤、分页。返回 items 与 total。
    """
    try:
        data = account_service.list_accounts(status=status, skip=skip, limit=limit)
        return Result.succ(data).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()


@router.put("/account/{account_id}")
async def update_account(
    account_id: str,
    account: AccountUpdate,
    account_service: AccountService = Depends(get_account_service),
):
    """
    更新账户。
    """
    try:
        result = account_service.update_account(
            account_id, account.model_dump(exclude_unset=True)
        )
        if result is None:
            return Result.fail(
                CommonCodes.CODE_ERROR_DOMAIN_NOT_FOUND.code, "账户不存在"
            ).to_dict()
        return Result.succ(result).to_dict()
    except ValueError as e:
        return Result.fail(CommonCodes.CODE_ERROR_PARAMS.code, str(e)).to_dict()
    except Exception as e:
        return Result.fail_message(f"更新账户失败: {e}").to_dict()


@router.delete("/account/{account_id}")
async def delete_account(
    account_id: str,
    account_service: AccountService = Depends(get_account_service),
):
    """
    删除账户。
    """
    success = account_service.delete_account(account_id)
    if not success:
        return Result.fail_message("账户不存在或删除失败").to_dict()
    return Result.succ().to_dict()
