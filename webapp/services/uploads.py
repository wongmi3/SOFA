"""webapp/services/uploads.py — screenshot storage under data/screenshots/."""
from __future__ import annotations

import uuid

from fastapi import HTTPException, UploadFile

import config

ALLOWED = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
MAX_BYTES = 10 * 1024 * 1024


async def save_screenshot(entity_type: str, entity_id: int, file: UploadFile) -> str:
    """Validate and store an upload; returns the path relative to SCREENSHOTS_DIR."""
    ext = ALLOWED.get(file.content_type or "")
    if ext is None:
        raise HTTPException(415, f"Only PNG/JPEG/WebP screenshots (got {file.content_type})")
    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "Screenshot too large (max 10 MB)")
    if not data:
        raise HTTPException(400, "Empty file")

    subdir = config.SCREENSHOTS_DIR / f"{entity_type}_{entity_id}"
    subdir.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex + ext
    (subdir / name).write_bytes(data)
    return f"{entity_type}_{entity_id}/{name}"


def delete_file(relpath: str) -> None:
    path = (config.SCREENSHOTS_DIR / relpath).resolve()
    if path.is_relative_to(config.SCREENSHOTS_DIR.resolve()) and path.is_file():
        path.unlink()
