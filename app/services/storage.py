"""Safe local file storage for product images, receipts, and protected digital files."""

import re
import secrets
from pathlib import Path
from typing import Optional
from fastapi import HTTPException, UploadFile
from app.config import DIGITAL_FILES_DIR, IMAGES_DIR, MAX_FILE_BYTES, MAX_IMAGE_BYTES, RECEIPTS_DIR

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
BLOCKED_FILE_EXTS = {".php", ".phtml", ".exe", ".bat", ".cmd", ".sh", ".ps1", ".jsp", ".asp", ".aspx"}


def _detect_image_magic(head: bytes) -> bool:
    if head.startswith(b"\xff\xd8\xff"):
        return True  # JPEG
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return True  # PNG
    if head.startswith((b"GIF87a", b"GIF89a")):
        return True  # GIF
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return True  # WebP
    return False


async def save_image(upload: UploadFile, dest_dir: Path = IMAGES_DIR, allow_svg: bool = False) -> str:
    if not upload or not upload.filename:
        raise HTTPException(status_code=400, detail="فایلی انتخاب نشده است.")
    ext = Path(upload.filename).suffix.lower()
    allowed = IMAGE_EXTS | ({".svg"} if allow_svg else set())
    if ext not in allowed:
        raise HTTPException(status_code=400, detail="فرمت تصویر مجاز نیست (فقط JPG، PNG، WebP یا GIF).")

    data = await upload.read(MAX_IMAGE_BYTES + 1)
    if len(data) == 0:
        raise HTTPException(status_code=400, detail="فایل تصویر خالی است.")
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="حجم تصویر بیشتر از حد مجاز است.")

    if ext != ".svg" and not _detect_image_magic(data[:16]):
        raise HTTPException(status_code=400, detail="محتوای فایل با فرمت تصویر معتبر مطابقت ندارد.")

    dest_dir.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(12)}{ext}"
    (dest_dir / name).write_bytes(data)
    return name


async def save_receipt(upload: UploadFile) -> str:
    return await save_image(upload, dest_dir=RECEIPTS_DIR, allow_svg=False)


async def save_digital_file(upload: UploadFile) -> tuple[str, str, int]:
    """Returns (display_name, stored_name, size_bytes)."""
    if not upload or not upload.filename:
        raise HTTPException(status_code=400, detail="فایلی انتخاب نشده است.")
    orig_name = Path(upload.filename).name
    ext = Path(orig_name).suffix.lower()
    if ext in BLOCKED_FILE_EXTS:
        raise HTTPException(status_code=400, detail="آپلود این پسوند فایل مجاز نیست. لطفاً فایل را در قالب ZIP فشرده کنید.")

    safe_display = re.sub(r"[^\w\u0600-\u06FF.\- ()]+", "_", orig_name)[:180] or f"file{ext}"
    stored_name = f"{secrets.token_hex(16)}{ext}"
    dest = DIGITAL_FILES_DIR / stored_name
    DIGITAL_FILES_DIR.mkdir(parents=True, exist_ok=True)

    total = 0
    with dest.open("wb") as out:
        while True:
            chunk = await upload.read(1024 * 256)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_FILE_BYTES:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(status_code=400, detail="حجم فایل بیشتر از حد مجاز است.")
            out.write(chunk)

    if total == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="فایل آپلودشده خالی است.")
    return safe_display, stored_name, total


def remove_file_safe(directory: Path, filename: Optional[str]) -> None:
    if not filename:
        return
    clean = Path(filename).name
    target = (directory / clean).resolve()
    try:
        target.relative_to(directory.resolve())
        if target.is_file():
            target.unlink(missing_ok=True)
    except (ValueError, OSError):
        pass
