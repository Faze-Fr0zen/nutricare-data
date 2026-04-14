"""
OCR 调用封装（对接外部 OCR FastAPI）。

你给的参考 OCR 服务端入口约定：
- `POST /api/start`：入参 `{ "file_path": "xxx" }`，返回 `{ "status": "running", "task_id": "..." }`
- `GET  /api/result/{task_id}`：轮询直到任务结束，成功时返回 `{ status: "success", state: "finished", files: [...] }`
- `GET  /results/{relative_path}`：下载 OCR 产物（通常包含 `.mmd` 或 `.md` 文本文件）

本模块的主要职责：
1) 触发 OCR 任务
2) 轮询结果
3) （可选）读取 OCR 结果文本
4) 更新 MongoDB：`doc_ocr_record` 的 `ocr_status / ocr_engine / error_message`
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote, urljoin
from urllib.request import Request, urlopen

import config
from src.constants import ERROR_MESSAGE, OCR_ENGINE, OCR_STATUS, TASK_ID
from src.service import DocOcrRecordService

logger = logging.getLogger(__name__)


DEFAULT_OCR_MODEL_URL = "http://127.0.0.1:6006"
DEFAULT_OCR_ENGINE_NAME = "deepseek-ocr-fastapi"


@dataclass(frozen=True)
class OcrStartResponse:
    status: str
    task_id: Optional[str] = None
    message: Optional[str] = None


def _normalize_base_url(base_url: str) -> str:
    base = (base_url or "").strip()
    if not base:
        return DEFAULT_OCR_MODEL_URL
    return base.rstrip("/") + "/"


def _http_post_json(url: str, payload: dict[str, Any], timeout_sec: int) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8")
    req = Request(
        url=url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)


def _http_get_json(url: str, timeout_sec: int) -> dict[str, Any]:
    req = Request(url=url, method="GET")
    with urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)


def _http_get_text(url: str, timeout_sec: int) -> str:
    req = Request(url=url, method="GET")
    with urlopen(req, timeout=timeout_sec) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _choose_ocr_text_file(files: list[str]) -> Optional[str]:
    """
    优先选择 `.mmd`（排除 `_det` 目录/文件），其次 `.md`。

    返回：`files` 中的相对路径字符串；无匹配则为 None。
    """
    if not files:
        return None
    # 产物名可能包含子目录，按字符串匹配即可
    mmd_candidates = [
        f
        for f in files
        if isinstance(f, str)
        and f.lower().endswith(".mmd")
        and "_det" not in os.path.basename(f)
        and "_det" not in f
    ]
    if mmd_candidates:
        # 稳定选择：排序后取第一个
        mmd_candidates.sort()
        return mmd_candidates[0]

    md_candidates = [f for f in files if isinstance(f, str) and f.lower().endswith(".md")]
    if md_candidates:
        md_candidates.sort()
        return md_candidates[0]

    return None


def ocr_handle_doc(
    *,
    storage_subdir: str,
    relative_path: str,
    absolute_path: str,
    document_id: str,
    ticket_id: Optional[str] = None,
    task_id: Optional[str] = None,
    ocr_model_url: Optional[str] = None,
    ocr_engine_name: Optional[str] = None,
    timeout_sec: int = 600,
    poll_interval_sec: float = 2.0,
    prompt: str = "<image>\n",
    validate_local_file: bool = True,
    read_text_from_result: bool = True,
    start_payload_extra: Optional[dict[str, Any]] = None,
    retry_if_failed: bool = False,
) -> dict[str, Any]:
    """
    对单条文档执行 OCR，并写入 `doc_ocr_record`。

    返回内容（尽量稳定且可序列化）：
    - `ocr_status`: `succeeded` / `failed`
    - `ocr_task_id`: OCR 服务端生成的 task_id（若触发了任务）
    - `result_files`: OCR 服务端产物文件列表（相对 result_dir）
    - `full_text`: 可选，读取到的 `.mmd/.md` 文本
    """
    base_url = _normalize_base_url(ocr_model_url or getattr(config, "OCR_MODEL_URL", None))
    engine_name = (ocr_engine_name or DEFAULT_OCR_ENGINE_NAME).strip() or DEFAULT_OCR_ENGINE_NAME

    # 1) 幂等：成功则直接返回
    doc_ocr_svc = DocOcrRecordService()
    existing = doc_ocr_svc.get_one(document_id)
    if existing:
        existing_status = str(existing.get(OCR_STATUS) or "").strip().lower()
        if existing_status == "succeeded":
            return {
                "ocr_status": "succeeded",
                "ocr_task_id": existing.get(TASK_ID),
                "result_files": [],
                "full_text": None,
                "ocr_engine": existing.get(OCR_ENGINE) or engine_name,
            }
        if existing_status == "failed" and not retry_if_failed:
            return {
                "ocr_status": "failed",
                "ocr_task_id": existing.get(TASK_ID),
                "result_files": [],
                "full_text": None,
                "ocr_engine": existing.get(OCR_ENGINE) or engine_name,
            }

    # 2) 基本参数校验
    storage_subdir_val = (storage_subdir or "").strip()
    relative_path_val = (relative_path or "").strip()
    absolute_path_val = (absolute_path or "").strip()
    if not storage_subdir_val:
        raise ValueError("storage_subdir 不能为空")
    if not relative_path_val:
        raise ValueError("relative_path 不能为空")
    if not absolute_path_val:
        raise ValueError("absolute_path 不能为空")
    if not (document_id or "").strip():
        raise ValueError("document_id 不能为空")

    if validate_local_file:
        # 注意：这只是本机校验；OCR 后端可能在共享文件系统上访问同一路径。
        p = Path(absolute_path_val)
        if not p.is_file():
            raise FileNotFoundError(f"OCR 输入文件不存在: {absolute_path_val}")

    start_url = urljoin(base_url, "api/start")
    result_url_tpl = urljoin(base_url, "api/result/")

    payload: dict[str, Any] = {
        "file_path": absolute_path_val,
    }
    if prompt:
        payload["prompt"] = prompt
    if start_payload_extra:
        payload.update(start_payload_extra)

    # 3) 触发 OCR
    try:
        start_json = _http_post_json(start_url, payload=payload, timeout_sec=min(30, max(5, timeout_sec)))
    except Exception as e:
        err = f"OCR 启动请求失败: {e}"
        logger.exception(err)
        # 失败占位落库
        doc_ocr_svc.persist_ocr_failure_as_placeholder(
            storage_subdir_val,
            relative_path_val,
            ticket_id=ticket_id,
            document_id=document_id,
            task_id=task_id,
            error_message=err,
            ocr_engine=engine_name,
        )
        raise

    start_resp = OcrStartResponse(
        status=str(start_json.get("status") or "").strip(),
        task_id=str(start_json.get("task_id") or "").strip() or None,
        message=str(start_json.get("message") or "").strip() or None,
    )
    if start_resp.status != "running" or not start_resp.task_id:
        err = f"OCR 启动失败: status={start_resp.status}, message={start_resp.message}"
        logger.error(err)
        doc_ocr_svc.persist_ocr_failure_as_placeholder(
            storage_subdir_val,
            relative_path_val,
            ticket_id=ticket_id,
            document_id=document_id,
            task_id=task_id,
            error_message=err,
            ocr_engine=engine_name,
        )
        raise RuntimeError(err)

    ocr_task_id = start_resp.task_id
    stored_task_id = task_id or ocr_task_id

    # 4) 轮询结果
    deadline = time.time() + max(1, int(timeout_sec))
    last_state: Optional[dict[str, Any]] = None

    while time.time() < deadline:
        try:
            result_json = _http_get_json(result_url_tpl + quote(ocr_task_id, safe=""), timeout_sec=30)
            last_state = result_json
        except Exception as e:
            logger.warning("OCR 轮询失败（将继续重试）：%s", e)
            time.sleep(poll_interval_sec)
            continue

        status = str(last_state.get("status") or "").strip().lower()
        if status == "running":
            time.sleep(poll_interval_sec)
            continue

        if status == "success":
            # server: {status: "success", state: "finished", result_dir: "...", files:[...]}
            result_files = last_state.get("files") or []
            if not isinstance(result_files, list):
                result_files = []

            full_text: Optional[str] = None
            if read_text_from_result:
                chosen = _choose_ocr_text_file(result_files)
                if chosen:
                    try:
                        download_url = urljoin(base_url, "results/")
                        # `results/` 下面的路径允许包含 `/`，因此 safe='/'。
                        text_url = download_url + quote(chosen, safe="/")
                        full_text = _http_get_text(text_url, timeout_sec=60)
                    except Exception as e:
                        # 读取失败不影响 OCR 状态（通常也只是为了后续向量化）
                        logger.warning("读取 OCR 文本失败：%s", e)
                        full_text = None

            # 5) 成功落库
            doc_ocr_svc.upsert_ocr_record(
                storage_subdir_val,
                relative_path_val,
                ticket_id=ticket_id,
                document_id=document_id,
                task_id=stored_task_id,
                ocr_status="succeeded",
                ocr_engine=engine_name,
                error_message=None,
            )
            return {
                "ocr_status": "succeeded",
                "ocr_task_id": ocr_task_id,
                "result_files": result_files,
                "full_text": full_text,
                "ocr_engine": engine_name,
            }

        # status == "error" 或其它异常值
        err_msg = str(last_state.get("message") or last_state.get("detail") or "OCR 结果异常")
        err = f"OCR 处理失败: {err_msg}"
        logger.error(err)
        doc_ocr_svc.persist_ocr_failure_as_placeholder(
            storage_subdir_val,
            relative_path_val,
            ticket_id=ticket_id,
            document_id=document_id,
            task_id=stored_task_id,
            error_message=err,
            ocr_engine=engine_name,
        )
        raise RuntimeError(err)

    # 轮询超时
    err = f"OCR 处理超时：timeout_sec={timeout_sec}"
    logger.error(err)
    doc_ocr_svc.persist_ocr_failure_as_placeholder(
        storage_subdir_val,
        relative_path_val,
        ticket_id=ticket_id,
        document_id=document_id,
        task_id=stored_task_id,
        error_message=err,
        ocr_engine=engine_name,
    )
    raise TimeoutError(err)
