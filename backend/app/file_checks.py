"""
Checking uploaded files by what they are, not what they claim to be.

A browser (or a script) sends whatever Content-Type and file name it likes.
These helpers read no more than the size limit allows, look at the file's
first bytes, and only accept the formats GigEzee actually uses. The type
stored with the file is the one found in the bytes.
"""

import re
from typing import Iterable, Optional

from fastapi import HTTPException, UploadFile

JPEG = "image/jpeg"
PNG = "image/png"
WEBP = "image/webp"
PDF = "application/pdf"

IMAGES = (JPEG, PNG, WEBP)

# What browsers and phones call the same formats
ALIASES = {"image/jpg": JPEG, "image/pjpeg": JPEG, "application/x-pdf": PDF}


def sniff(data: bytes) -> Optional[str]:
    head = data[:16]

    if head.startswith(b"\xff\xd8\xff"):
        return JPEG

    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG

    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return WEBP

    if head.startswith(b"%PDF-"):
        return PDF

    return None


def declared(content_type: Optional[str]) -> str:
    value = (content_type or "").split(";")[0].strip().lower()
    return ALIASES.get(value, value)


async def read_checked(
    file: UploadFile,
    max_bytes: int,
    allowed: Iterable[str],
    too_large: str,
    wrong_type: str,
) -> tuple:
    """
    (bytes, real content type) of an upload that is one of `allowed`, is
    what it says it is and fits in `max_bytes`; a 400 otherwise. Reads at
    most one byte more than the limit, so a huge file is never held whole.
    """
    allowed = tuple(allowed)
    claimed = declared(file.content_type)

    if claimed not in allowed:
        raise HTTPException(status_code=400, detail=wrong_type)

    data = await file.read(max_bytes + 1)

    if not data:
        raise HTTPException(status_code=400, detail="That file is empty.")

    if len(data) > max_bytes:
        raise HTTPException(status_code=400, detail=too_large)

    actual = sniff(data)

    if actual is None or actual not in allowed or actual != claimed:
        raise HTTPException(status_code=400, detail="That file isn't what it says it is. " + wrong_type)

    return data, actual


UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._ ()-]+")


def safe_file_name(name: Optional[str], fallback: str) -> str:
    """A display name for a stored file: no folders, no control characters, not too long."""
    base = (name or "").replace("\\", "/").split("/")[-1]
    base = UNSAFE_NAME.sub("_", base).strip(" ._")[:120]
    return base or fallback
