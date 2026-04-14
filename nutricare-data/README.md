# nutricare-data

数据采集与处理后端项目（Python），按架构分为业务层、基础设施层、数据层。

## 项目结构

```
nutricare-data/
├── business_layer/          # 业务层
│   ├── collection_manager/   # 采集管理器
│   ├── collection_preprocessor/   # 采集前置处理器
│   ├── collection_executor/  # 采集执行器
│   ├── collection_postprocessor/ # 采集后置处理器
│   ├── task_queue/           # 任务队列
│   ├── health_management/    # 健康管理
│   ├── toolkits/             # 工具集
│   │   ├──business_toolkit/  # 业务工具
│   │   └──crawler_toolkit/   # 爬虫工具
│   ├── metadata_management/  # 元数据管理
│   ├── algorithm_package/    # 算法包
│   ├── de_weight/            # 文档/内容去重（业务编排）
│   └── rag_integration/      # RAG集成
├── infrastructure/           # 基础设施层
│   ├── llm/                  # 大语言模型
│   ├── ocr_model/            # OCR模型
│   └── inhouse_rag/          # 自研RAG
├── data_layer/               # 数据层
│   ├── mongodb/              # MongoDB 存储
│   ├── local_storage/        # 本地存储
│   └── operations/           # 运维
├── config.py                 # 全局配置（常量）
├── main.py                   # FastAPI 对外入口
├── requirements.txt
└── README.md
```

## 全局配置

配置在根目录 `config.py` 中，为模块级常量（与 bge-m3-http 同风格），直接修改即可。

在代码中使用：

```python

from src import config

# config.HOST, config.PORT, config.MONGODB_URL 等
```

常用项：`APP_NAME`、`APP_VERSION`、`DEBUG`、`HOST`、`PORT`、`MONGODB_URL`、`MONGODB_DB`、`LOCAL_STORAGE_PATH`，以及可选的 `LLM_API_BASE`、`LLM_API_KEY`、`OCR_MODEL_URL`、`RAG_SERVICE_URL`。

## 运行方式

项目使用 FastAPI 对外暴露 API，入口为根目录 `main.py`。

```bash
# 安装依赖
pip install -r requirements.txt

# 启动服务（开发模式，支持热重载）
python main.py

# 或使用 uvicorn 指定参数
uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

启动后访问：
- 根路径/健康检查: http://127.0.0.1:8000/
- 健康接口: http://127.0.0.1:8000/health
- API 文档: http://127.0.0.1:8000/docs
