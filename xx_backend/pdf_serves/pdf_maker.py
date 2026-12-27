from uuid import uuid4

from weasyprint import HTML

from config.path_conf import NOTES_DIR, NOTES_URL_PREFIX, ensure_dirs


def pdf_maker_weasyprint(data, task_id):
    ensure_dirs()
    name = f"{task_id}.pdf"
    temporary = NOTES_DIR / f"{task_id}-{uuid4().hex}.tmp"
    try:
        HTML(string=data).write_pdf(str(temporary))
        if temporary.stat().st_size == 0:
            raise ValueError("PDF 文件为空")
        temporary.replace(NOTES_DIR / name)
    finally:
        temporary.unlink(missing_ok=True)
    return f"{NOTES_URL_PREFIX}/{name}"
