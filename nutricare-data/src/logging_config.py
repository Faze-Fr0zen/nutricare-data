"""
统一日志输出配置：
- 写入日志文件
- 按天分割滚动（midnight rotation）

建议在应用入口（main.py）尽早调用 `setup_logging()`，避免其它模块在导入阶段产生日志但尚未配置 handler。
"""

from __future__ import annotations

import logging
import os
from logging.handlers import TimedRotatingFileHandler

import config

_CONFIGURED = False


def setup_logging() -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return

    log_dir = getattr(config, "LOG_DIR", "./logs")
    retention_days = int(getattr(config, "LOG_RETENTION_DAYS", 14))
    app_name = str(getattr(config, "APP_NAME", "app"))
    debug = bool(getattr(config, "DEBUG", False))
    level = logging.DEBUG if debug else logging.INFO

    os.makedirs(log_dir, exist_ok=True)

    log_file_base = os.path.join(log_dir, f"{app_name}.log")
    file_handler = TimedRotatingFileHandler(
        log_file_base,
        when="midnight",
        interval=1,
        backupCount=max(1, retention_days),
        encoding="utf-8",
        delay=True,  # 首次写入时再创建文件，避免无日志时创建空文件
    )
    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.setLevel(level)

    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # 避免重复 setup_logging() 时 handler 越加越多
    for h in list(root_logger.handlers):
        root_logger.removeHandler(h)

    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)

    # 让 uvicorn 相关日志也走 root handlers
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.setLevel(level)
        lg.propagate = True

    _CONFIGURED = True

