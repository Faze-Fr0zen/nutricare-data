# 采集前置处理器实现

import logging
import shlex
import threading
from typing import Any, Optional

from src.constants import RESPONSE_ID, SCRIPT_ARGS, SCRIPT_ID, SCRIPT_PATH, MESSAGE, TICKET_ID

logger = logging.getLogger(__name__)

# 预处理结果中写入的执行记录 ID 键名
EXECUTION_RECORD_ID_KEY = "execution_record_id"
# 解析后的脚本参数列表键名（供执行器直接使用）
SCRIPT_ARGS_PARSED_KEY = "_script_args_parsed"

_instance: Optional["CollectionPreprocessor"] = None
_instance_lock = threading.Lock()


def get_instance() -> "CollectionPreprocessor":
    """返回 CollectionPreprocessor 单例（线程安全）。"""
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = CollectionPreprocessor()
    return _instance


def _strip_python_main_prefix(args: list[str]) -> list[str]:
    """若参数列表以 python main.py 开头则去掉该前缀，只保留后面部分。"""
    if len(args) >= 2 and args[0].lower() == "python" and args[1].lower() == "main.py":
        return args[2:]
    if len(args) >= 1 and args[0].strip().lower() == "python main.py":
        return args[1:]
    return args


def _parse_script_args(script_args: Any) -> list[str]:
    """将 script_args（可能为 str/list/dict）转为子进程参数列表。若以 python main.py 开头则去掉该前缀。"""
    if script_args is None:
        return []
    if isinstance(script_args, list):
        raw = [str(x) for x in script_args]
    elif isinstance(script_args, str):
        raw = shlex.split(script_args.strip()) if script_args.strip() else []
    elif isinstance(script_args, dict):
        raw = [f"--{k}={v}" for k, v in script_args.items()]
    else:
        return []
    return _strip_python_main_prefix(raw)


class CollectionPreprocessor:
    """
    采集前置处理器：在采集任务执行前做参数校验、补全、风控等。
    """

    def preprocess(
        self,
        task_id: str,
        task_params: dict[str, Any],
    ) -> dict[str, Any] | bool:
        """
        执行预处理。

        :param task_id: 任务标识（任务 id）
        :param task_params: 任务参数（如 script_path、script_id、script_args）
        :return: 处理后的 task_params（含 execution_record_id、_script_args_parsed）；校验失败时返回 False
        """
        _script_path = (task_params.get(SCRIPT_PATH) or "").strip()
        _script_id = (task_params.get(SCRIPT_ID) or "").strip()
        # 先创建执行记录，便于任何分支停止时都能更新状态
        record_id = self._create_execution_record(task_id, task_params)
        result = dict(task_params)
        result[EXECUTION_RECORD_ID_KEY] = record_id
        try:
            # 1.校验 script_path、script_id 是否存在且有效
            from src.service.ticket_service import TicketService
            TicketService.validate_script_params(_script_path, _script_id)
            if not _script_path or not _script_id:
                raise ValueError("执行采集前须同时配置 script_path 与 script_id")
            # 2.校验代码包解压目录内存在 main.py 和 requirements.txt
            self._validate_package_files(_script_path)
            # 3.解析 script_args，转换为虚拟环境中的命令行参数
            result[SCRIPT_ARGS_PARSED_KEY] = _parse_script_args(task_params.get(SCRIPT_ARGS))
            return result
        except ValueError as e:
            logger.warning("预处理校验失败: %s", e)
            result[SCRIPT_ARGS_PARSED_KEY] = []
            result[MESSAGE] = str(e)
            return result
        except Exception as e:
            logger.exception("预处理异常: %s", e)
            result[SCRIPT_ARGS_PARSED_KEY] = []
            result[MESSAGE] = str(e)
            return result

    def _validate_package_files(self, script_path: str) -> None:
        """2. 校验代码包解压目录内存在 main.py 和 requirements.txt。"""
        from src.business_layer.toolkits.business_toolkit.venv_manager import PackageVenvManager
        from src.business_layer.toolkits.business_toolkit.package_validator import validate_package

        extracted_dir = PackageVenvManager._extracted_dir_from_script_path(script_path)
        if extracted_dir is None or not extracted_dir.is_dir():
            raise ValueError("脚本不在已解压代码包目录下，无法校验 main.py/requirements.txt")
        validate_package(extracted_dir)

    def _create_execution_record(
        self,
        task_id: str,
        task_params: dict[str, Any]
    ) -> str:
        """4. 增加执行记录，返回记录的 id。"""
        from src.service.execution_record_service import ExecutionRecordService

        ticket_id = (task_params.get(TICKET_ID) or "").strip() or None
        script_id = (task_params.get(SCRIPT_ID) or "").strip() or None
        script_path = (task_params.get(SCRIPT_PATH) or "").strip() or None
        record = ExecutionRecordService().create_record(
            ticket_id=ticket_id,
            task_id=task_id,
            script_id=script_id,
            script_path=script_path,
        )
        return record[RESPONSE_ID]
