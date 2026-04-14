"""
业务调用逻辑：上传、采集等接口的实际处理，由 main 层调用。
"""
import hashlib
import shutil
from datetime import datetime, timezone
from pathlib import Path
from bson import ObjectId

import config
from src.constants import (
    DOC_ID,
    MD5,
    ORIGINAL_NAME,
    PATH,
    RESPONSE_ID,
    SAVED_NAME,
    SHA256,
    SIZE,
    UPLOAD_TIME,
    ZIP_PATH,
)
from src.data_layer.local_storage import get_local_storage
from src.data_layer.mongodb import MongoRepository
from src.business_layer.toolkits.business_toolkit.package_zip import (
    extract_zip_to_packages,
    save_zip_archive,
)
from src.business_layer.toolkits.business_toolkit.package_validator import validate_package


class PackagService:

    def __init__(self) -> None:
        self._storage = get_local_storage()
        self._packages_repo = MongoRepository(config.PACKAGES_COLLECTION)

    def upload_package(
        self,
        filename: str,
        contents: bytes
    ) -> dict:
        """
        上传代码包：须为 zip，解压到指定目标路径，
        校验包含 requirements.txt 与 main.py 后写入 MongoDB，PATH 存入口文件路径。

        :param filename: 上传时的文件名
        :param contents: 文件字节内容
        :param target_base_path: zip 存档等使用的根路径，为 None 时使用 config.LOCAL_STORAGE_PATH
        :param extract_target_path: 解压保存的目标路径（直接传入），为 None 时使用 target_base_path/packages/{timestamp}_{stem}
        :return: {"id": str, "path": str, "size": int}
        :raises ValueError: 文件名无效、非 zip、或代码包不合法
        :raises OSError: 解压/写入失败
        """
        if not filename or filename.strip() == "":
            raise ValueError("缺少有效文件名")
        base_name = Path(filename).name
        if not base_name.lower().endswith(".zip"):
            raise ValueError("代码包须为 zip 压缩包")

        upload_time = datetime.now(timezone.utc)
        timestamp = upload_time.strftime("%Y%m%d_%H%M%S")
        stem = Path(filename).stem
        subdir = f"{timestamp}_{stem}"
        # 使用 Path 拼接并 resolve，兼容 Windows / Linux / macOS 路径分隔符
        target_path = (
            Path(config.LOCAL_STORAGE_PATH) / Path(config.PACKAGES_DIR) / subdir
        ).resolve()
        try:
            extracted_dir = extract_zip_to_packages(contents, Path(target_path / stem).resolve())
            entry_path = validate_package(extracted_dir)
            zip_file_path = (
                target_path
                / filename
            ).resolve()
            zip_path = save_zip_archive(contents, zip_file_path)
        except ValueError:
            cleanup_dir = target_path
            if cleanup_dir.exists():
                shutil.rmtree(cleanup_dir, ignore_errors=True)
            raise
        entry_path_str = str(entry_path.resolve())
        zip_path_str = str(zip_path)

        md5_hex = hashlib.md5(contents).hexdigest()
        file_record = {
            ORIGINAL_NAME: base_name,
            PATH: entry_path_str,
            ZIP_PATH: zip_path_str,
            SIZE: len(contents),
            MD5: md5_hex,
            SHA256: hashlib.sha256(contents).hexdigest(),
            UPLOAD_TIME: upload_time,
            SAVED_NAME: subdir,
        }
        result = self._packages_repo.insert_one(file_record)
        return {
            RESPONSE_ID: str(result.inserted_id),
            PATH: entry_path_str,
            SIZE: len(contents),
        }

    def delete_package(self, package_id: str, delete_source: bool = True) -> bool:
        """
        删除代码包：按 id 查记录，可选删除磁盘上的 zip 及/或解压目录，并删除数据库记录。

        :param package_id: 代码包 id（MongoDB _id 的字符串形式）
        :param delete_source: True 时删除整个包目录（zip + 解压内容）；False 时仅删除解压后的文件目录，保留 zip
        :return: 是否找到并删除（未找到返回 False）
        :raises ValueError: package_id 无效
        """
        if not package_id or not ObjectId.is_valid(package_id):
            raise ValueError("无效的代码包 id")
        oid = ObjectId(package_id)
        doc = self._packages_repo.find_one({DOC_ID: oid})
        if not doc:
            return False
        zip_val = doc.get(ZIP_PATH)
        if zip_val:
            try:
                zip_path = Path(zip_val)
                if zip_path.exists() and zip_path.is_file():
                    package_dir = zip_path.parent
                    if delete_source:
                        if package_dir.exists():
                            shutil.rmtree(package_dir, ignore_errors=True)
                    else:
                        # 仅删除解压后的目录（与 zip 同名的目录），保留 zip 文件
                        extracted_dir = Path(package_dir / zip_path.stem).resolve
                        if extracted_dir.exists() and extracted_dir.is_dir():
                            shutil.rmtree(extracted_dir, ignore_errors=True)
            except OSError:
                pass
        result = self._packages_repo.delete_one({DOC_ID: oid})
        return result.deleted_count > 0
