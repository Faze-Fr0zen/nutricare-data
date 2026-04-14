"""
结果结构字段名常量，用于 Result / Pages 的 to_dict() 及序列化，避免魔法字符串。
"""

# Result 返回体字段（与 Java / 前端约定一致）
SUCCESS = "success"
CODE = "code"
MESSAGE = "message"
DATA = "data"

# Pages 分页字段（驼峰命名与 Java 一致）
PAGE_NUM = "pageNum"
PAGE_SIZE = "pageSize"
TOTAL = "total"
ROWS = "rows"
