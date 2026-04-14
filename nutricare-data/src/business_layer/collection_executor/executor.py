# 采集执行器 - 在子线程中执行具体采集任务

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional, Tuple

from src.constants import MESSAGE, SCRIPT_PATH, TICKET_ID, ENV_TASK_ID, ENV_TICKET_ID
from src.business_layer.toolkits.business_toolkit.venv_manager import PackageVenvManager

logger = logging.getLogger(__name__)


def _delete_package_venv(script_path: str) -> None:
    """
    删除代码包虚拟环境（委托给 PackageVenvManager）。
    """
    PackageVenvManager.delete_venv(script_path)


class CollectionExecutor:
    """采集执行器：执行具体的数据采集任务，由采集管理器在子线程中调用。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def run(
        self,
        task_id: str,
        stop_event: threading.Event,
        task_params: Optional[dict[str, Any]] = None,
    ) -> None:
        """
        在子线程中执行采集任务。管理器通过 stop_event 通知停止。

        :param task_id: 任务标识
        :param stop_event: 停止信号，set() 时执行器应尽快退出
        :param task_params: 可选任务参数（如 script_path、script_id、script_args）
        """
        task_params = task_params or {}
        try:
            self._execute(task_id, stop_event, task_params)
        except Exception as e:
            logger.error("采集任务 %s 执行异常: %s", task_id, e)

    def _execute(
        self,
        task_id: str,
        stop_event: threading.Event,
        task_params: dict[str, Any],
    ) -> None:
        """
        具体采集逻辑：预处理 -> 解析脚本 -> 执行脚本 -> 后处理。
        执行过程中应定期检查 stop_event.is_set() 以便响应停止。
        """
        logger.info("开始执行采集任务 task_id=%s, params=%s", task_id, task_params)
        from src.business_layer.collection_preprocessor.preprocessor import (
            EXECUTION_RECORD_ID_KEY,
            SCRIPT_ARGS_PARSED_KEY,
        )

        if stop_event.is_set():
            logger.info("采集任务 %s 收到停止信号，已跳过执行", task_id)
            return

        # 1) 预处理（先创建执行记录再校验，任一分支停止都能更新状态）
        params = self._preprocess(task_id, task_params)
        if params is False:
            logger.warning("采集任务 %s 预处理异常", task_id)
            return
        if params.get(MESSAGE):
            logger.warning("采集任务 %s 预处理校验未通过", task_id)
            self._postprocess(
                task_id,
                task_params,
                params.get(EXECUTION_RECORD_ID_KEY),
                False,
                params.get(MESSAGE),
            )
            return
        if stop_event.is_set():
            logger.info("采集任务 %s 预处理后收到停止信号", task_id)
            self._postprocess(
                task_id, task_params, params.get(EXECUTION_RECORD_ID_KEY), False, "任务被停止"
            )
            return

        script_path = (task_params.get(SCRIPT_PATH) or "").strip()

        # 2) 执行脚本（传入 task_id/ticket_id，子进程可通过环境变量读取）
        success, error_message = False, None
        ticket_id = task_params.get(TICKET_ID) or task_id
        try:
            args = params.get(SCRIPT_ARGS_PARSED_KEY) or []
            success, error_message = self._run_script(script_path, args, stop_event, task_id, ticket_id)
            if stop_event.is_set():
                logger.info("采集任务 %s 执行中被停止", task_id)
                success, error_message = False, "任务已停止"
                return
        except Exception as e:
            logger.exception("采集任务 %s 执行脚本异常: %s", task_id, e)
            success, error_message = False, str(e)
        finally:
            self._postprocess(task_id, task_params, params.get(EXECUTION_RECORD_ID_KEY), success, error_message)
            # 线程结束前删除该次任务使用的 .venv，下次同一工单再被调度时会重新初始化、安装，结束再删
            _delete_package_venv(script_path)
            logger.info("采集任务 %s 执行完毕，success=%s", task_id, success)


    def _preprocess(self, task_id: str, task_params: dict[str, Any]) -> dict[str, Any] | bool:
        """采集前预处理，可接入 collection_preprocessor。校验失败时返回 False。"""
        try:
            from src.business_layer.collection_preprocessor import get_instance
            result = get_instance().preprocess(task_id, task_params)
            if result is False:
                return False
            return result if result is not None else task_params
        except ImportError:
            return task_params

    def _postprocess(
        self,
        task_id: str,
        task_params: dict[str, Any],
        execution_record_id: str,
        success: bool,
        error_message: Optional[str] = None,
    ) -> None:
        """采集后处理，可接入 collection_postprocessor；error_message 会落库供前端展示。"""
        try:
            from src.business_layer.collection_postprocessor import get_instance
            get_instance().postprocess(task_id, task_params, execution_record_id, success, error_message)
        except ImportError:
            pass

    def _run_script(
        self,
        script_path: str,
        args: list[str],
        stop_event: threading.Event,
        task_id: str,
        ticket_id: str,
    ) -> Tuple[bool, Optional[str]]:
        """
        执行脚本：.py 优先用代码包 venv（按需创建+安装依赖），其它按可执行文件执行。
        将 task_id/ticket_id 注入环境变量，代码包执行时可通过 os.environ 读取。
        返回 (是否成功, 错误信息)；成功时错误信息为 None，失败时为用户可见文案（会写入执行记录供前端展示）。
        """
        path = Path(script_path)
        if not path.exists():
            return False, "脚本不存在"

        # 每个 subprocess 使用独立 env，多任务并发时各代码包子进程的 NUTRICARE_* 互不干扰
        env = {**os.environ, ENV_TASK_ID: task_id, ENV_TICKET_ID: ticket_id}

        cmd: list[str]
        if path.suffix.lower() == ".py":
            python_exe = sys.executable
            extracted_dir = PackageVenvManager._extracted_dir_from_script_path(script_path)
            if extracted_dir is not None:
                from src.business_layer.toolkits.business_toolkit.package_validator import REQUIREMENTS_FILE
                req_path = extracted_dir / REQUIREMENTS_FILE
                if req_path.is_file():
                    venv_python, venv_error = PackageVenvManager.ensure_venv(extracted_dir, req_path)
                    if venv_error is not None:
                        logger.error("虚拟环境创建失败: %s", venv_error)
                        return False, venv_error
                    if venv_python:
                        python_exe = venv_python
                        logger.info("使用代码包虚拟环境 Python 执行脚本: %s", python_exe)
                    else:
                        logger.warning("未使用虚拟环境，将使用当前解释器执行脚本: %s", python_exe)
            cmd = [python_exe, script_path] + args
        else:
            cmd = [script_path] + args

        # 用 Popen + 轮询 stop_event，避免 stop_task 只能软停止、无法终止子进程
        timeout_seconds = 3600
        start_ts = time.monotonic()
        proc: Optional[subprocess.Popen[str]] = None
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=path.parent,
                env=env,
            )

            while True:
                if stop_event.is_set():
                    logger.info("停止信号触发，终止子进程: %s", cmd)
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        try:
                            proc.kill()
                        except Exception:
                            pass
                        proc.wait(timeout=10)

                    # 确保 pipes 不会卡住
                    try:
                        _, _ = proc.communicate(timeout=1)
                    except Exception:
                        pass
                    return False, "任务已停止"

                rc = proc.poll()
                if rc is not None:
                    stdout, stderr = proc.communicate()
                    if rc != 0:
                        logger.warning(
                            "脚本退出码非 0: %s, stderr=%s", rc, (stderr or "").strip()
                        )
                        err = (stderr or "").strip()
                        if len(err) > 1000:
                            err = err[:1000] + "..."
                        return False, err or "脚本执行失败"
                    return True, None

                if time.monotonic() - start_ts > timeout_seconds:
                    logger.error("脚本执行超时: %s", script_path)
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        pass
                    return False, "脚本执行超时"

                time.sleep(0.2)

        except Exception as e:
            logger.error("执行脚本异常: %s", e)
            return False, str(e)
        finally:
            # 防御式：若异常导致进程仍在跑，尽力回收
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass

