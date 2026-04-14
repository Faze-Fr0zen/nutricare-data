# 本地存储 - 文件写入等实现（路径兼容 Linux / Windows）

import threading
from pathlib import Path
from typing import Optional

from src import config

_instance: Optional["LocalStorage"] = None
_instance_lock = threading.Lock()


def get_local_storage() -> "LocalStorage":
    """获取 LocalStorage 的全局唯一实例。"""
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = LocalStorage()
    return _instance


class LocalStorage:
    """本地文件系统存储：基于配置根路径的安全文件读写。"""

    def __init__(self) -> None:
        """
        初始化本地存储。
        存储位置使用 config.LOCAL_STORAGE_PATH 与 config.PACKAGES_DIR 组合。
        """
        local_storage_path = getattr(config, "LOCAL_STORAGE_PATH", None)
        packages_dir = getattr(config, "PACKAGES_DIR", None)
        if not local_storage_path or not str(local_storage_path).strip():
            raise ValueError("LOCAL_STORAGE_PATH 未配置或为空")
        if not packages_dir or not str(packages_dir).strip():
            raise ValueError("PACKAGES_DIR 未配置或为空")
        self._root = Path(local_storage_path).resolve()
        # 路径不存在则创建（根目录）
        self._root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, relative_path: str) -> Path:
        """将相对路径解析为绝对路径，禁止路径穿越。使用 pathlib 以兼容 Linux/Windows。"""
        # Path 接受 "/" 与 "\\"，在各系统下解析一致
        full = (self._root / relative_path).resolve()
        root_resolved = self._root.resolve()
        try:
            full.relative_to(root_resolved)
        except ValueError:
            raise ValueError("path 不允许超出存储根目录") from None
        return full

    def write(self, relative_path: str, data: bytes) -> Path:
        """
        将字节数据写入相对路径对应文件，父目录不存在则创建。

        :param relative_path: 相对于存储根目录的路径，如 packages/xxx.zip
        :param data: 要写入的字节内容
        :return: 写入后的绝对路径
        :raises ValueError: 路径非法（超出根目录）
        :raises OSError: 写入失败
        """
        target = self._resolve(relative_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def read(self, relative_path: str) -> bytes:
        """
        读取相对路径对应文件的全部字节。

        :param relative_path: 相对于存储根目录的路径
        :return: 文件内容
        :raises ValueError: 路径非法
        :raises OSError: 读取失败
        """
        target = self._resolve(relative_path)
        return target.read_bytes()

    def exists(self, relative_path: str) -> bool:
        """判断相对路径对应的文件或目录是否存在。"""
        try:
            target = self._resolve(relative_path)
            return target.exists()
        except ValueError:
            return False
