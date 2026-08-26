"""Structured, secret-free results shared by acquisition services."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class AuthenticationStatus(StrEnum):
    VALID = "VALID"
    INVALID_FORMAT = "INVALID_FORMAT"
    AUTH_FAILED = "AUTH_FAILED"
    NETWORK_ERROR = "NETWORK_ERROR"
    PORTAL_ERROR = "PORTAL_ERROR"


class DownloadOutcome(StrEnum):
    DOWNLOADED_VALID = "DOWNLOADED_VALID"
    EXISTS_VALID = "EXISTS_VALID"
    AUTH_FAILED = "AUTH_FAILED"
    DOWNLOAD_FAILED = "DOWNLOAD_FAILED"
    INVALID_CONTENT = "INVALID_CONTENT"
    ZERO_BYTE_RESPONSE = "ZERO_BYTE_RESPONSE"
    NETWORK_ERROR = "NETWORK_ERROR"


@dataclass(frozen=True, slots=True)
class CookieHeader:
    """Validated Cookie header held in memory; repr deliberately hides its value."""

    value: str
    pair_count: int

    def __repr__(self) -> str:
        return f"CookieHeader(value=<redacted>, pair_count={self.pair_count})"


@dataclass(frozen=True, slots=True)
class AuthenticationResult:
    status: AuthenticationStatus
    http_status: int | None = None
    message: str = ""


@dataclass(frozen=True, slots=True)
class FileValidation:
    valid: bool
    status: str


@dataclass(frozen=True, slots=True)
class DownloadResult:
    source_url: str
    destination_path: Path
    outcome: DownloadOutcome
    http_status: int | None = None
    bytes_written: int = 0
    validation_status: str = ""
    sha256: str = ""
    error_category: str = ""
    error_message: str = ""


@dataclass(frozen=True, slots=True)
class OutputLayout:
    root: Path
    corpus: Path
    metadata: Path
    runs: Path

