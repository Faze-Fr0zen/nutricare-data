"""
统一封装后端返回结果。
提供 Result、Code、CommonCodes、Pages。
"""
from dataclasses import dataclass, field
from typing import Any, Generic, List, TypeVar

from .result_keys import (
    CODE,
    DATA,
    MESSAGE,
    PAGE_NUM,
    PAGE_SIZE,
    ROWS,
    SUCCESS,
    TOTAL,
)

T = TypeVar("T")


@dataclass
class Code:
    """状态码：英文 code + 中文 message，支持 message 模板参数。"""

    code: str
    message: str

    def set_params(self, *params: str) -> "Code":
        """用 params 格式化 message（如 message 为 '用户 %s 不存在'）。"""
        self.message = self.message % params if params else self.message
        return self


# 成功码
CODE_SUCC = Code("succ", "执行成功")


class CommonCodes:
    """通用错误码。"""

    CODE_ERROR_UNKNOWN = Code("err.unknown", "未知错误")
    CODE_ERROR_DOMAIN_NOT_FOUND = Code("err.domain.not.found", "领域对象未找到")
    CODE_ERROR_PARAMS = Code("err.params", "无效的参数")
    CODE_ERROR_NOT_SUPPORT = Code("err.not.support", "暂不支持")
    CODE_ERROR_INTERNAL = Code("err.internal", "内部错误")


@dataclass
class Result(Generic[T]):
    """
    统一返回结果：success + code + message + data。
    """

    success: bool
    message: str
    code: str = ""
    data: Any = None

    def is_success(self) -> bool:
        return self.success

    def not_success(self) -> bool:
        return not self.success

    def to_dict(self) -> dict:
        """转为字典，用于 FastAPI 等 JSON 响应。"""
        out: dict = {
            SUCCESS: self.success,
            CODE: self.code,
            MESSAGE: self.message,
        }
        if self.data is not None:
            out[DATA] = self.data
        return out

    # ---------- 成功 ----------
    @staticmethod
    def succ(data: Any = None) -> "Result[Any]":
        """成功：无参为无返回数据，传 data 为带数据。"""
        if data is None:
            return Result(
                success=True, code=CODE_SUCC.code, message=CODE_SUCC.message
            )
        return Result(
            success=True,
            code=CODE_SUCC.code,
            message=CODE_SUCC.message,
            data=data,
        )

    # ---------- 失败 ----------
    @staticmethod
    def fail_code(code: Code) -> "Result[None]":
        """失败，使用 Code。"""
        return Result(success=False, code=code.code, message=code.message)

    @staticmethod
    def fail_code_params(code: Code, *params: str) -> "Result[None]":
        """失败，使用 Code 并格式化 message 参数。"""
        code.set_params(*params)
        return Result(success=False, code=code.code, message=code.message)

    @staticmethod
    def fail_message(message: str) -> "Result[None]":
        """失败，仅自定义 message。"""
        return Result(success=False, message=message)

    @staticmethod
    def fail(code: str, message: str) -> "Result[None]":
        """失败，自定义 code 与 message。"""
        return Result(success=False, code=code, message=message)

    @staticmethod
    def fail_result(other: "Result[Any]") -> "Result[None]":
        """失败，沿用另一个 Result 的 code。"""
        return Result(success=False, code=other.code, message=other.message)

    @staticmethod
    def fail_exception(e: Exception) -> "Result[None]":
        """失败，使用异常信息。"""
        return Result(success=False, message=str(e) or "未知异常")

    @staticmethod
    def fail_exception_with_code(code: str, e: Exception) -> "Result[None]":
        """失败，自定义 code + 异常信息。"""
        return Result(success=False, code=code, message=str(e) or "未知异常")


@dataclass
class Pages(Generic[T]):
    """分页结果：页码、页大小、总数、当前页行数据。"""

    page_num: int
    page_size: int
    total: int
    rows: List[T] = field(default_factory=list)

    def to_dict(self) -> dict:
        """转为字典，便于放入 Result.data。"""
        return {
            PAGE_NUM: self.page_num,
            PAGE_SIZE: self.page_size,
            TOTAL: self.total,
            ROWS: self.rows,
        }
