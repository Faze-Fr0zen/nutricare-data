"""
统一返回结果封装。
"""
from .result import (
    CODE_SUCC,
    Code,
    CommonCodes,
    Pages,
    Result,
)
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

__all__ = [
    "CODE",
    "CODE_SUCC",
    "Code",
    "CommonCodes",
    "DATA",
    "MESSAGE",
    "PAGE_NUM",
    "PAGE_SIZE",
    "Pages",
    "Result",
    "ROWS",
    "SUCCESS",
    "TOTAL",
]
