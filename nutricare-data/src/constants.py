"""
工单等业务使用的公共字段名常量，避免魔法字符串。
"""
from typing import Literal, TypeAlias
# MongoDB 文档主键字段名
DOC_ID = "_id"
# 接口返回中的 id 字段名
RESPONSE_ID = "id"

# 工单字段名
TITLE = "title"
DESCRIPTION = "description"
CREATOR_NAME = "creator_name"
CREATOR_CODE = "creator_code"
STATUS = "status"
CATEGORY = "category"
SCRIPT_ID = "script_id"
SCRIPT_PATH = "script_path"
SCRIPT_ARGS = "script_args"
EXECUTION_FREQUENCY = "execution_frequency"
CREATED_AT = "created_at"
UPDATED_AT = "updated_at"
IS_DELETED = "is_deleted"
DELETED_AT = "deleted_at"
SCHEDULED_AT = "scheduled_at"  # 第一次执行时间
TICKET_ID = "ticket_id"  # 关联工单 ID
# 任务队列：采集工单使用的主题名
TASK_QUEUE_TOPIC_COLLECTION = "collection"
# 任务队列：文档去重（待计算/比对数据指纹的文档元数据）
TASK_QUEUE_TOPIC_DOC_DEDUP = "DOC_DEDUP"

TICKET_EXECUTION_FREQUENCIES = (
    "once",
    "never",
    "minutely",
    "hourly",
    "daily",
    "weekly",
    "monthly",
    "yearly",
)

ExecutionFrequencyType: TypeAlias = Literal[
    "once",
    "never",
    "minutely",
    "hourly",
    "daily",
    "weekly",
    "monthly",
    "yearly",
]

# 采集执行记录字段名
TASK_ID = "task_id"  # 任务 ID（队列/调度侧任务标识）
STARTED_AT = "started_at"
FINISHED_AT = "finished_at"
MESSAGE = "message"

# 工单可更新字段集合
TICKET_ALLOWED_UPDATE_FIELDS = frozenset({
    TITLE,
    DESCRIPTION,
    CREATOR_NAME,
    CREATOR_CODE,
    STATUS,
    CATEGORY,
    SCRIPT_ID,
    SCRIPT_PATH,
    SCRIPT_ARGS,
    SCHEDULED_AT,
    EXECUTION_FREQUENCY,
})

# 代码包字段名
PATH = "path"
ZIP_PATH = "zip_path"
SIZE = "size"
MD5 = "md5"
SHA256 = "sha256"
UPLOAD_TIME = "upload_time"
SAVED_NAME = "saved_name"
ORIGINAL_NAME = "original_name"

# 账户字段名
USERNAME = "username"
DISPLAY_NAME = "display_name"
PHONE = "phone"

# 账户状态
ACCOUNT_STATUS_ACTIVE = "active"
ACCOUNT_STATUS_INACTIVE = "inactive"
ACCOUNT_STATUSES = (ACCOUNT_STATUS_ACTIVE, ACCOUNT_STATUS_INACTIVE)

# 账户可更新字段集合
ACCOUNT_ALLOWED_UPDATE_FIELDS = frozenset({
    USERNAME,
    DISPLAY_NAME,
    PHONE,
    STATUS,
})
# 账户关联角色（赋权）
ROLE_IDS = "role_ids"
# 账户密码（存储哈希，不可逆）
PASSWORD_HASH = "password_hash"
# 登录会话字段
SESSION_TOKEN = "token"
SESSION_ACCOUNT_ID = "account_id"
SESSION_EXPIRES_AT = "expires_at"

# 权限字段名
PERMISSION_CODE = "code"  # 权限唯一编码，如 ticket:create
PERMISSION_NAME = "name"  # 显示名称
# 使用 DESCRIPTION 作为权限描述

# 权限状态
PERMISSION_STATUS_ACTIVE = "active"
PERMISSION_STATUS_INACTIVE = "inactive"
PERMISSION_STATUSES = (PERMISSION_STATUS_ACTIVE, PERMISSION_STATUS_INACTIVE)
# 权限父子级：父权限 ID，空/不存在为顶级
PARENT_ID = "parent_id"
# 权限排序（数字越小越靠前）
SORT_ORDER = "sort_order"

# 角色字段名
ROLE_CODE = "code"  # 角色唯一编码
ROLE_NAME = "name"  # 显示名称
# 使用 DESCRIPTION 作为角色描述
PERMISSION_IDS = "permission_ids"  # 角色拥有的权限 ID 列表
# 角色排序（数字越小越靠前）
ROLE_SORT_ORDER = "sort_order"

# 角色状态
ROLE_STATUS_ACTIVE = "active"
ROLE_STATUS_INACTIVE = "inactive"
ROLE_STATUSES = (ROLE_STATUS_ACTIVE, ROLE_STATUS_INACTIVE)

# 文档元数据集合：唯一键与字段名
KEY_STORAGE_SUBDIR = "storage_subdir"
KEY_RELATIVE_PATH = "relative_path"
KEY_ABSOLUTE_PATH = "absolute_path"
KEY_TASK_ID = "task_id"
# 代码包子进程可通过环境变量读取当前任务/工单（采集执行器 subprocess 注入）
ENV_TASK_ID = "NUTRICARE_TASK_ID"
ENV_TICKET_ID = "NUTRICARE_TICKET_ID"
KEY_FILE_TYPE = "file_type"
KEY_METADATA = "metadata"
# SIZE, MD5, TICKET_ID, STATUS, CREATED_AT, UPDATED_AT 已在上方定义

# 文档数据指纹：一条记录对应一篇文档元数据（document_id = doc_metadata._id 字符串）
FINGERPRINT_DOCUMENT_ID = "document_id"
KHASH = "khash"  # 存 list[str]，如多页/多块指纹
# 与 khash 同文档：LSH 去重路由结果（route_with_hashes_lsh 返回值的可序列化副本）
KHASH_COMPARATOR = "khash_comparator"

# 文档处理记录：与文档元数据通过 storage_subdir + relative_path 关联
PROCESS_RESULT = "process_result"
PROCESS_DESCRIPTION = "process_description"
PROCESSOR_NAME = "processor_name"
PROCESSOR_CODE = "processor_code"

# 文档 OCR 记录字段名（doc_ocr_record 与 doc_metadata / doc_processing 对齐）
OCR_STATUS = "ocr_status"
OCR_ENGINE = "ocr_engine"
ERROR_MESSAGE = "error_message"
