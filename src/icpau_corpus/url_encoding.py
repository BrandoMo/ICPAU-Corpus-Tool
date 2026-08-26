"""ICPAU URL encoding and redirect-origin policy."""

from __future__ import annotations

import urllib.parse
import urllib.request
from collections.abc import Iterable
from typing import Any


ALLOWED_HOSTS = frozenset({"icpauportal.com", "www.icpauportal.com"})
PATH_SAFE = "/%:@!$()*+,;=-._~"
QUERY_SAFE = "=&%/:;+?,@!$()*-._~"


class UnsafeUrlError(ValueError):
    """Raised when a source or redirect leaves the permitted portal boundary."""


def encode_url(raw_url: str) -> str:
    """Encode path and query independently while preserving existing escapes."""
    parts = urllib.parse.urlsplit(raw_url.strip())
    path = urllib.parse.quote(parts.path, safe=PATH_SAFE)
    query = urllib.parse.quote(parts.query, safe=QUERY_SAFE)
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, query, ""))


def validate_target_url(
    url: str,
    *,
    allowed_hosts: Iterable[str] = ALLOWED_HOSTS,
    require_https: bool = True,
) -> None:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    allowed = {item.lower().rstrip(".") for item in allowed_hosts}
    try:
        port = parts.port
    except ValueError as exc:
        raise UnsafeUrlError("The URL has an invalid port.") from exc
    if require_https and parts.scheme.lower() != "https":
        raise UnsafeUrlError("Only HTTPS portal URLs are allowed.")
    if not require_https and parts.scheme.lower() not in {"http", "https"}:
        raise UnsafeUrlError("Only HTTP(S) test URLs are allowed.")
    if host not in allowed:
        raise UnsafeUrlError("The URL host is outside the permitted portal boundary.")
    if require_https and port not in (None, 443):
        raise UnsafeUrlError("Only the standard HTTPS port is allowed.")
    if parts.username is not None or parts.password is not None:
        raise UnsafeUrlError("Embedded URL credentials are not allowed.")


def normalize_url(
    raw_url: str,
    *,
    allowed_hosts: Iterable[str] = ALLOWED_HOSTS,
    require_https: bool = True,
) -> str:
    encoded = encode_url(raw_url)
    validate_target_url(encoded, allowed_hosts=allowed_hosts, require_https=require_https)
    parts = urllib.parse.urlsplit(encoded)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower().rstrip(".")
    port = parts.port
    default_port = 443 if scheme == "https" else 80
    netloc = host if port in (None, default_port) else f"{host}:{port}"
    return urllib.parse.urlunsplit((scheme, netloc, parts.path, parts.query, ""))


class RestrictedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow redirects only to approved hosts under the configured scheme policy."""

    def __init__(
        self,
        *,
        allowed_hosts: Iterable[str] = ALLOWED_HOSTS,
        require_https: bool = True,
    ) -> None:
        super().__init__()
        self.allowed_hosts = frozenset(allowed_hosts)
        self.require_https = require_https

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        absolute = urllib.parse.urljoin(req.full_url, newurl)
        validate_target_url(
            absolute,
            allowed_hosts=self.allowed_hosts,
            require_https=self.require_https,
        )
        return super().redirect_request(req, fp, code, msg, headers, absolute)

