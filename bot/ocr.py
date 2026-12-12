"""Local Tesseract OCR helper for PNG/JPG Jira attachments (never sends images externally)."""

from __future__ import annotations

import shutil
from io import BytesIO

import pytesseract
from PIL import Image

MAX_IMAGE_BYTES = 20 * 1024 * 1024  # 20 MB
ALLOWED_EXTENSIONS = (".png", ".jpg", ".jpeg")


def is_tesseract_installed() -> bool:
    return shutil.which("tesseract") is not None


def is_supported_image(filename: str, size_bytes: int) -> bool:
    lower = (filename or "").lower()
    return lower.endswith(ALLOWED_EXTENSIONS) and 0 < size_bytes <= MAX_IMAGE_BYTES


def extract_ocr_text(image_bytes: bytes, filename: str) -> str:
    """Run local Tesseract OCR on PNG/JPG bytes and label output as untrusted."""
    if not is_supported_image(filename, len(image_bytes)):
        return ""
    with Image.open(BytesIO(image_bytes)) as img:
        text = pytesseract.image_to_string(img).strip()
    if not text:
        return ""
    return f"OCR text from screenshot (may be inaccurate) [{filename}]:\n{text}"
