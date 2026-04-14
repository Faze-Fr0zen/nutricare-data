"""
代码包虚拟环境管理器：负责创建、管理和清理代码包的虚拟环境
"""
import hashlib
import logging
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

# 每个代码包 venv 的依赖缓存标记文件（内容为 requirements 文件哈希，用于按需重装）
VENV_REQ_HASH_FILE = ".req_hash"
PIP_INSTALL_TIMEOUT = 300
# 虚拟环境创建重试：次数 2（即最多尝试 2 次），间隔 10 秒
VENV_CREATE_MAX_RETRIES = 2
VENV_CREATE_RETRY_INTERVAL_SECONDS = 10


class PackageVenvManager:
    """代码包虚拟环境管理器"""

    @staticmethod
    def ensure_venv(extracted_dir: Path, req_path: Path) -> Tuple[Optional[str], Optional[str]]:
        """
        按需为代码包准备虚拟环境并安装 requirements.txt；有缓存则跳过安装。
        创建失败时重试，最多 2 次，间隔 10 秒。
        使用 --without-pip + get-pip.py 绕过 ensurepip，避免调试模式失败。
        返回 (venv 内 Python 可执行文件路径, 错误信息)
        """
        venv_dir = extracted_dir / ".venv"
        hash_file = venv_dir / VENV_REQ_HASH_FILE
        req_content = req_path.read_bytes()
        req_hash = hashlib.sha256(req_content).hexdigest()

        # 检查缓存是否有效
        if venv_dir.exists() and hash_file.exists() and hash_file.read_text().strip() == req_hash:
            python_exe = venv_dir / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
            if python_exe.exists():
                return str(python_exe), None
            logger.warning("缓存存在但虚拟环境不完整，将重新创建: %s", venv_dir)

        last_error: Optional[str] = None
        for attempt in range(VENV_CREATE_MAX_RETRIES):
            if attempt > 0:
                time.sleep(VENV_CREATE_RETRY_INTERVAL_SECONDS)
                if venv_dir.exists():
                    try:
                        shutil.rmtree(venv_dir)
                    except OSError:
                        pass
            result = PackageVenvManager._create_venv_once(extracted_dir, req_path, venv_dir, hash_file, req_hash)
            if result[0] is not None:
                return result
            last_error = result[1]
            if attempt < VENV_CREATE_MAX_RETRIES - 1:
                logger.warning("虚拟环境创建第 %d 次失败，%d 秒后重试: %s", attempt + 1, VENV_CREATE_RETRY_INTERVAL_SECONDS, last_error)
        return None, last_error

    @staticmethod
    def _create_venv_once(
        extracted_dir: Path,
        req_path: Path,
        venv_dir: Path,
        hash_file: Path,
        req_hash: str,
    ) -> Tuple[Optional[str], Optional[str]]:
        """单次创建虚拟环境并安装依赖，失败返回 (None, 错误信息)。"""
        if venv_dir.exists():
            try:
                shutil.rmtree(venv_dir)
                logger.info("已删除原有虚拟环境，将重新创建: %s", venv_dir)
            except OSError as e:
                return None, f"无法清理原有虚拟环境: {e}"

        # Step 1: 创建无 pip 的虚拟环境
        try:
            subprocess.run([
                sys.executable, "-m", "venv", "--without-pip", str(venv_dir)
            ], check=True, capture_output=True, text=True)
            logger.info("已创建无 pip 的虚拟环境: %s", venv_dir)
        except subprocess.CalledProcessError as e:
            return None, f"创建虚拟环境失败: {e.stderr or str(e)}"

        # Step 2: 下载 get-pip.py
        get_pip_path = venv_dir / "get-pip.py"
        try:
            urllib.request.urlretrieve(
                "https://bootstrap.pypa.io/get-pip.py",
                str(get_pip_path)
            )
        except Exception as e:
            return None, f"下载 get-pip.py 失败: {e}"

        # Step 3: 安装 pip 到虚拟环境
        python_exe = venv_dir / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
        try:
            result = subprocess.run(
                [str(python_exe), str(get_pip_path), "--no-warn-script-location", "--disable-pip-version-check"],
                capture_output=True,
                text=True,
                timeout=120,
                cwd=str(extracted_dir),
            )
            if result.returncode != 0:
                detail = (result.stderr or result.stdout).strip()
                if len(detail) > 500:
                    detail = detail[:500] + "..."
                return None, f"安装 pip 失败: {detail}"
            logger.info("已成功安装 pip 到虚拟环境")
        except subprocess.TimeoutExpired:
            return None, "安装 pip 超时"
        except Exception as e:
            return None, f"安装 pip 异常: {e}"

        # Step 4: 安装项目依赖
        pip_exe = venv_dir / ("Scripts" if os.name == "nt" else "bin") / ("pip.exe" if os.name == "nt" else "pip")
        try:
            proc = subprocess.run(
                [str(pip_exe), "install", "-r", str(req_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=PIP_INSTALL_TIMEOUT,
                cwd=str(extracted_dir),
            )
            if proc.returncode != 0:
                detail = (proc.stderr or "").strip()
                if len(detail) > 500:
                    detail = detail[:500] + "..."
                return None, f"pip 安装依赖失败: {detail}" if detail else "pip 安装依赖失败"
            try:
                hash_file.write_text(req_hash)
            except OSError as e:
                logger.warning("写入依赖缓存失败（不影响执行）: %s", e)
            logger.info("已安装代码包依赖: %s", req_path)
        except subprocess.TimeoutExpired:
            return None, "pip 安装超时"
        except Exception as e:
            return None, f"安装依赖异常: {e}"

        return str(python_exe), None

    @staticmethod
    def delete_venv(script_path: str) -> None:
        """
        在线程结束前删除该次任务使用的代码包 .venv，下次同一工单再次被调度时会重新创建并安装。
        仅当脚本属于 packages 下解压目录时才会删除对应 .venv，并打 INFO 日志。
        """
        extracted_dir = PackageVenvManager._extracted_dir_from_script_path(script_path)
        if extracted_dir is None:
            return
        venv_dir = extracted_dir / ".venv"
        if not venv_dir.exists():
            return
        try:
            shutil.rmtree(venv_dir, ignore_errors=True)
            logger.info("任务结束，已删除代码包虚拟环境: %s", venv_dir)
        except Exception as e:
            logger.error("删除代码包虚拟环境失败: %s", e)

    @staticmethod
    def _extracted_dir_from_script_path(script_path: str) -> Optional[Path]:
        """从入口脚本路径向上找一层，返回脚本所在目录的 Path。"""
        try:
            return Path(script_path).resolve().parent
        except Exception:
            return None
