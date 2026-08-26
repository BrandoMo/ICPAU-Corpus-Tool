"""Low-cost acquisition-file validation and streaming hashes."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

from .models import FileValidation


CHUNK_SIZE = 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(block)
    return digest.hexdigest()


def _head_tail(path: Path, head_size: int = 4096, tail_size: int = 16384) -> tuple[bytes, bytes]:
    with path.open("rb") as handle:
        head = handle.read(head_size)
        size = path.stat().st_size
        handle.seek(max(0, size - tail_size))
        tail = handle.read(tail_size)
    return head, tail


def validate_file(path: Path, expected_suffix: str, content_type: str = "") -> FileValidation:
    if not path.exists() or not path.is_file():
        return FileValidation(False, "FILE_NOT_FOUND")
    if path.stat().st_size == 0:
        return FileValidation(False, "ZERO_BYTE_FILE")

    suffix = expected_suffix.lower()
    head, tail = _head_tail(path)
    lower_head = head.lower()
    looks_html = (
        "text/html" in content_type.lower()
        or b"<!doctype html" in lower_head
        or b"<html" in lower_head[:2000]
    )
    if looks_html:
        auth_terms = (b"login", b"log in", b"sign in", b"password", b"session", b"authentication")
        return FileValidation(
            False,
            "AUTH_HTML_RESPONSE" if any(term in lower_head for term in auth_terms) else "HTML_RESPONSE",
        )

    if suffix == ".pdf":
        if not head.startswith(b"%PDF-"):
            return FileValidation(False, "SIGNATURE_MISMATCH_PDF")
        if b"%%EOF" not in tail:
            return FileValidation(False, "PDF_MISSING_EOF_MARKER")
        return FileValidation(True, "PDF_VALID_BASIC")

    if suffix == ".zip":
        try:
            with zipfile.ZipFile(path, "r") as archive:
                if archive.testzip() is not None:
                    return FileValidation(False, "ZIP_CORRUPT_MEMBER")
        except (zipfile.BadZipFile, OSError, EOFError):
            return FileValidation(False, "BAD_ZIP_CONTAINER")
        return FileValidation(True, "ZIP_CONTAINER_VALID")

    return FileValidation(True, "VALID_UNRECOGNIZED_EXTENSION")

