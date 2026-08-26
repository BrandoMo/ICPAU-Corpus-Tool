"""Low-level, resumable downloader with validated atomic file promotion."""

from __future__ import annotations

import hashlib
import http.client
import os
import urllib.error
import urllib.request
from collections.abc import Iterable
from pathlib import Path

from .authentication import USER_AGENT
from .file_validation import CHUNK_SIZE, sha256_file, validate_file
from .models import CookieHeader, DownloadOutcome, DownloadResult
from .url_encoding import ALLOWED_HOSTS, RestrictedRedirectHandler, UnsafeUrlError, normalize_url, validate_target_url


def _result(
    source_url: str,
    destination: Path,
    outcome: DownloadOutcome,
    **values: object,
) -> DownloadResult:
    return DownloadResult(source_url=source_url, destination_path=destination, outcome=outcome, **values)  # type: ignore[arg-type]


def download_file(
    source_url: str,
    destination_path: Path,
    cookie: CookieHeader,
    *,
    opener: object | None = None,
    timeout: float = 60.0,
    allowed_hosts: Iterable[str] = ALLOWED_HOSTS,
    require_https: bool = True,
) -> DownloadResult:
    """Download one known URL; this function does not discover or classify content."""
    destination = Path(destination_path)
    try:
        normalized_url = normalize_url(
            source_url,
            allowed_hosts=allowed_hosts,
            require_https=require_https,
        )
    except (UnsafeUrlError, ValueError):
        return _result(
            source_url,
            destination,
            DownloadOutcome.DOWNLOAD_FAILED,
            error_category="UNSAFE_URL",
            error_message="The source URL failed the portal safety policy.",
        )

    expected_suffix = destination.suffix.lower()
    if destination.exists():
        validation = validate_file(destination, expected_suffix)
        if validation.valid:
            return _result(
                source_url,
                destination,
                DownloadOutcome.EXISTS_VALID,
                bytes_written=destination.stat().st_size,
                validation_status=validation.status,
                sha256=sha256_file(destination),
            )

    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return _result(
            source_url,
            destination,
            DownloadOutcome.DOWNLOAD_FAILED,
            error_category="LOCAL_IO_ERROR",
            error_message="The destination directory could not be created.",
        )

    part_path = destination.with_name(destination.name + ".part")
    try:
        part_path.unlink(missing_ok=True)
    except OSError:
        return _result(
            source_url,
            destination,
            DownloadOutcome.DOWNLOAD_FAILED,
            error_category="LOCAL_IO_ERROR",
            error_message="A stale partial file could not be removed.",
        )

    request = urllib.request.Request(
        normalized_url,
        headers={
            "Cookie": cookie.value,
            "User-Agent": USER_AGENT,
            "Accept": "application/pdf,application/zip,application/octet-stream,*/*;q=0.8",
            "Accept-Encoding": "identity",
        },
    )
    active_opener = opener or urllib.request.build_opener(
        RestrictedRedirectHandler(allowed_hosts=allowed_hosts, require_https=require_https)
    )
    http_status: int | None = None
    try:
        with active_opener.open(request, timeout=timeout) as response:  # type: ignore[attr-defined]
            http_status = int(getattr(response, "status", response.getcode()))
            content_type = response.headers.get("Content-Type", "")
            final_url = response.geturl()
            validate_target_url(final_url, allowed_hosts=allowed_hosts, require_https=require_https)
            if http_status in (401, 403):
                return _result(
                    source_url,
                    destination,
                    DownloadOutcome.AUTH_FAILED,
                    http_status=http_status,
                    error_category="AUTH_REJECTED",
                    error_message="The ICPAU session/cookie was rejected.",
                )
            if http_status not in (200, 206):
                return _result(
                    source_url,
                    destination,
                    DownloadOutcome.DOWNLOAD_FAILED,
                    http_status=http_status,
                    error_category="HTTP_ERROR",
                    error_message="The portal returned an unexpected HTTP status.",
                )

            digest = hashlib.sha256()
            total = 0
            with part_path.open("wb") as output:
                while True:
                    block = response.read(CHUNK_SIZE)
                    if not block:
                        break
                    output.write(block)
                    digest.update(block)
                    total += len(block)

            if total == 0:
                part_path.unlink(missing_ok=True)
                return _result(
                    source_url,
                    destination,
                    DownloadOutcome.ZERO_BYTE_RESPONSE,
                    http_status=http_status,
                    validation_status="ZERO_BYTE_FILE",
                    error_category="ZERO_BYTE_RESPONSE",
                    error_message="The portal returned HTTP success with an empty body.",
                )

            content_length = response.headers.get("Content-Length", "").strip()
            if content_length.isdigit() and int(content_length) != total:
                part_path.unlink(missing_ok=True)
                return _result(
                    source_url,
                    destination,
                    DownloadOutcome.DOWNLOAD_FAILED,
                    http_status=http_status,
                    bytes_written=total,
                    validation_status="CONTENT_LENGTH_MISMATCH",
                    error_category="INCOMPLETE_RESPONSE",
                    error_message="The response ended before the declared content length.",
                )

            validation = validate_file(part_path, expected_suffix, content_type)
            if not validation.valid:
                part_path.unlink(missing_ok=True)
                outcome = (
                    DownloadOutcome.AUTH_FAILED
                    if validation.status == "AUTH_HTML_RESPONSE"
                    else DownloadOutcome.INVALID_CONTENT
                )
                return _result(
                    source_url,
                    destination,
                    outcome,
                    http_status=http_status,
                    bytes_written=total,
                    validation_status=validation.status,
                    error_category=validation.status,
                    error_message=(
                        "The ICPAU session/cookie was rejected."
                        if outcome is DownloadOutcome.AUTH_FAILED
                        else "The response did not contain a valid expected file."
                    ),
                )

            os.replace(part_path, destination)
            return _result(
                source_url,
                destination,
                DownloadOutcome.DOWNLOADED_VALID,
                http_status=http_status,
                bytes_written=total,
                validation_status=validation.status,
                sha256=digest.hexdigest(),
            )
    except urllib.error.HTTPError as exc:
        outcome = DownloadOutcome.AUTH_FAILED if exc.code in (401, 403) else DownloadOutcome.DOWNLOAD_FAILED
        return _result(
            source_url,
            destination,
            outcome,
            http_status=exc.code,
            error_category="AUTH_REJECTED" if outcome is DownloadOutcome.AUTH_FAILED else "HTTP_ERROR",
            error_message=(
                "The ICPAU session/cookie was rejected."
                if outcome is DownloadOutcome.AUTH_FAILED
                else "The portal returned an HTTP error."
            ),
        )
    except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException):
        return _result(
            source_url,
            destination,
            DownloadOutcome.NETWORK_ERROR,
            http_status=http_status,
            error_category="NETWORK_ERROR",
            error_message="The ICPAU portal could not be reached.",
        )
    except UnsafeUrlError:
        return _result(
            source_url,
            destination,
            DownloadOutcome.DOWNLOAD_FAILED,
            http_status=http_status,
            error_category="UNSAFE_REDIRECT",
            error_message="The portal redirected outside the permitted boundary.",
        )
    except OSError:
        return _result(
            source_url,
            destination,
            DownloadOutcome.DOWNLOAD_FAILED,
            http_status=http_status,
            error_category="LOCAL_IO_ERROR",
            error_message="The temporary download could not be written or promoted.",
        )
    finally:
        if part_path.exists():
            try:
                part_path.unlink()
            except OSError:
                pass

