# config.py 全局配置

# 应用
APP_NAME = "nutricare-data"
APP_DESCRIPTION = "数据采集与处理服务"
APP_VERSION = "0.1.0"
DEBUG = False

# 服务
HOST = "0.0.0.0"
PORT = 8000

# 数据层
MONGODB_URL = "mongodb://192.168.10.56:27017"
MONGODB_DB = "nutricare"
# 认证库（可选），如 "admin"，用于 MongoClient(authSource="admin")
MONGODB_AUTH_SOURCE = None
LOCAL_STORAGE_PATH = "/data"
PACKAGES_DIR = "./packages"
# 资料库目录
DOCUMENTS_DIR = "./documents"
# 上传代码包记录写入的集合名
PACKAGES_COLLECTION = "packages"
# 工单集合名
TICKETS_COLLECTION = "tickets"
# 采集执行记录集合名
EXECUTION_RECORDS_COLLECTION = "execution_records"
# 账户集合名
ACCOUNTS_COLLECTION = "accounts"
# 权限集合名
PERMISSIONS_COLLECTION = "permissions"
# 角色集合名
ROLES_COLLECTION = "roles"
# 账户登录会话集合名
SESSIONS_COLLECTION = "account_sessions"
# 文档元数据集合名（MongoDB collection）
METADATA_COLLECTION = "doc_metadata"
# 文档处理记录集合名（所属工单、所属文档、处理结果等）
DOC_PROCESSING_COLLECTION = "doc_processing"
# 文档页级哈希集合名（关联 doc_metadata._id 与 khash）
DOC_HASH_COLLECTION = "doc_hash"
DOC_OCR_RECORD_COLLECTION="doc_ocr_record"
# 密码哈希盐（用于 login 校验，请生产环境配置为随机长字符串）
PASSWORD_SALT = "nutricare-data-salt"

# 基础设施（按需填写）
LLM_API_BASE = None
LLM_API_KEY = None
OCR_MODEL_URL = None
RAG_SERVICE_URL = None

# 日志
LOG_DIR = "/logs"
LOG_RETENTION_DAYS = 14
