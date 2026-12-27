import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = os.environ.get("DATA_DIR")
NOTES_DIR = Path(DATA_DIR) / "notes" if DATA_DIR else BASE_DIR / "static" / "notes"
UPLOAD_DIR = Path(DATA_DIR) / "uploads" if DATA_DIR else BASE_DIR / "uploads" / "materials"
FRONTEND_DIST = Path(os.getenv("LUMINA_WEB", BASE_DIR.parent / "xx_frontend" / "dist"))
NOTES_URL_PREFIX = "/api/notes"


def ensure_dirs():
    NOTES_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
