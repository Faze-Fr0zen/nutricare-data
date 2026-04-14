from pathlib import Path
from typing import Dict, List, Optional, Union

import fitz
from PIL import Image


class PdfRenderConfig:
    def __init__(
        self,
        dpi: int = 150,
        dpi_min: int = 72,
        default_start_page: int = 1,
        skip_bad_pages: bool = True,
        min_valid_pages: int = 1,
        collect_page_errors: bool = True,
        fallback_open_from_bytes: bool = True,
        try_repair_after_open: bool = True,
        collect_mupdf_warnings: bool = True,
    ) -> None:
        self.dpi = dpi
        self.dpi_min = dpi_min
        self.default_start_page = default_start_page
        self.skip_bad_pages = skip_bad_pages
        self.min_valid_pages = min_valid_pages
        self.collect_page_errors = collect_page_errors
        # 文件路径打开失败时，再尝试整文件读入内存后以 stream 打开（部分 xref 异常可缓解）
        self.fallback_open_from_bytes = fallback_open_from_bytes
        # PyMuPDF 1.27+：打开后对 PDF 做一次 repair，可减轻「syntax error / xref」类问题（大文件较慢）
        self.try_repair_after_open = try_repair_after_open
        # 返回结果中附带 MuPDF 警告文本（若接口可用）
        self.collect_mupdf_warnings = collect_mupdf_warnings


def _reset_mupdf_warnings() -> None:
    reset = getattr(fitz.TOOLS, "reset_mupdf_warnings", None)
    if callable(reset):
        reset()


def _read_mupdf_warnings() -> List[str]:
    fn = getattr(fitz.TOOLS, "mupdf_warnings", None)
    if not callable(fn):
        return []
    try:
        raw = fn()
    except Exception:
        return []
    if raw is None:
        return []
    if isinstance(raw, str):
        return [raw] if raw.strip() else []
    if isinstance(raw, (list, tuple)):
        return [str(x) for x in raw if str(x).strip()]
    return [str(raw)]


def _open_pdf_document(path: Path, cfg: PdfRenderConfig) -> fitz.Document:
    _reset_mupdf_warnings()
    last_exc: Optional[BaseException] = None
    try:
        return fitz.open(path)
    except Exception as exc:
        last_exc = exc
        if not cfg.fallback_open_from_bytes:
            raise ValueError(
                "无法打开 PDF（MuPDF 常报 xref/语法错误时请检查文件是否损坏）。路径: {0}。详情: {1}".format(
                    path, exc
                )
            ) from exc
    try:
        return fitz.open(stream=path.read_bytes(), filetype="pdf")
    except Exception as exc2:
        raise ValueError(
            "无法打开 PDF（路径打开与内存流打开均失败）。路径: {0}。首次错误: {1}；重试错误: {2}".format(
                path, last_exc, exc2
            )
        ) from exc2


def _maybe_repair_document(doc: fitz.Document, cfg: PdfRenderConfig) -> None:
    if not cfg.try_repair_after_open:
        return
    repair = getattr(doc, "repair", None)
    if not callable(repair):
        return
    try:
        repair()
    except Exception:
        # 部分损坏文件 repair 会失败，后续仍尝试按页渲染
        pass


def pdf_to_images(
    pdf_path: Union[str, Path],
    start_page: Optional[int] = None,
    end_page: Optional[int] = None,
    config: Optional[PdfRenderConfig] = None,
) -> Dict[str, object]:
    """将 PDF 渲染为 PIL 图像列表，并返回页级元数据（内存，不写文件）。"""
    cfg = config or PdfRenderConfig()
    page_start = start_page if start_page is not None else cfg.default_start_page
    path = Path(pdf_path)

    if not path.is_file():
        raise FileNotFoundError("PDF 文件不存在: {0}".format(path))
    if page_start < 1:
        raise ValueError("start_page 必须 >= 1，当前为 {0}".format(page_start))
    if cfg.dpi < cfg.dpi_min:
        raise ValueError("dpi 必须 >= {0}，当前为 {1}".format(cfg.dpi_min, cfg.dpi))

    doc = _open_pdf_document(path, cfg)
    _maybe_repair_document(doc, cfg)

    try:
        page_count = len(doc)
        if page_count == 0:
            raise ValueError("PDF 无有效页")

        i_start = page_start - 1
        i_end = (end_page if end_page is not None else page_count) - 1

        if i_start > i_end:
            raise ValueError("start_page 不能大于 end_page")
        if i_end >= page_count:
            raise ValueError("end_page 超出总页数 {0}".format(page_count))

        zoom = float(cfg.dpi) / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        images = []
        failed_pages = []

        for page_index in range(i_start, i_end + 1):
            try:
                page = doc.load_page(page_index)
                pix = page.get_pixmap(matrix=matrix, alpha=False)
                images.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
            except Exception as exc:
                if cfg.collect_page_errors:
                    failed_pages.append({"page_number": page_index + 1, "error": str(exc)})
                if not cfg.skip_bad_pages:
                    raise ValueError("页面渲染失败，页码: {0}".format(page_index + 1)) from exc

        valid_page_count = len(images)
        if valid_page_count < cfg.min_valid_pages:
            raise ValueError(
                "有效页数不足: valid_pages={0}, min_valid_pages={1}".format(
                    valid_page_count, cfg.min_valid_pages
                )
            )
        out: Dict[str, object] = {
            "images": images,
            "failed_pages": failed_pages,
            "valid_page_count": valid_page_count,
            "requested_page_count": i_end - i_start + 1,
        }
        if cfg.collect_mupdf_warnings:
            out["mupdf_warnings"] = _read_mupdf_warnings()
        if hasattr(doc, "is_repaired"):
            try:
                out["pdf_repaired_on_open"] = bool(doc.is_repaired)
            except Exception:
                pass
        return out
    finally:
        doc.close()
