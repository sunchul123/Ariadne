import logging
from pathlib import Path

logger = logging.getLogger(__name__)
SUPPORTED_SUFFIXES = {".pdf", ".txt", ".md"}
MAX_TEXT_LENGTH = 500_000
MAX_PDF_PAGES = 500


def check_suffix(filename):
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError("仅支持 PDF、TXT 和 MD 资料")
    return suffix


def _read_plain_text(path):
    for encoding in ("utf-8-sig", "gbk"):
        try:
            with path.open(encoding=encoding) as stream:
                return stream.read(MAX_TEXT_LENGTH + 1)
        except UnicodeDecodeError:
            continue
    raise ValueError("文件编码无法识别，请另存为 UTF-8 后重试")


def _read_pdf_text(path):
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    with path.open("rb") as stream:
        if not stream.read(1024).lstrip().startswith(b"%PDF-"):
            raise ValueError("文件内容不是 PDF")
        stream.seek(0)
        try:
            reader = PdfReader(stream)
            if reader.is_encrypted:
                raise ValueError("请先解锁 PDF，再上传资料")
            if len(reader.pages) > MAX_PDF_PAGES:
                raise ValueError(f"PDF 超过 {MAX_PDF_PAGES} 页，请拆分后上传")
        except PdfReadError as exc:
            raise ValueError("无法解析此 PDF") from exc
        pages = []
        length = 0
        for i, page in enumerate(reader.pages, 1):
            try:
                text = (page.extract_text() or "").strip()
            except Exception as exc:
                logger.warning("pdf_page_skipped page=%s type=%s", i, type(exc).__name__)
                continue
            if text:
                length += len(text)
                if length > MAX_TEXT_LENGTH:
                    raise ValueError("资料文字过多，请拆分后上传")
                pages.append(text)
        return "\n\n".join(pages)


def extract_text(path, suffix):
    path = Path(path)
    text = (_read_pdf_text(path) if suffix == ".pdf" else _read_plain_text(path)).strip()
    if not text:
        raise ValueError("文件中没有可提取的文字，请检查是否为空或为扫描件")
    if len(text) > MAX_TEXT_LENGTH:
        raise ValueError("资料文字过多，请拆分后上传")
    return text
