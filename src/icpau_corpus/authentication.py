"""In-memory Cookie parsing and explicit portal authentication classification."""

from __future__ import annotations

import http.client
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable

from .models import AuthenticationResult, AuthenticationStatus, CookieHeader
from .url_encoding import (
    ALLOWED_HOSTS,
    RestrictedRedirectHandler,
    UnsafeUrlError,
    normalize_url,
    validate_target_url,
)


AUTH_CHECK_URL = "https://icpauportal.com/online/downloads"
USER_AGENT = "ICPAU-Corpus-Tool/0.2 (+local application)"
PRIMARY_SESSION_COOKIE_NAME = "icpau_portal_session"
COOKIE_NAME = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
LOGIN_TERMS = (
    b"type=\"password\"",
    b"type='password'",
    b"name=\"password\"",
    b"name='password'",
    b"sign in",
    b"log in",
)


class CookieFormatError(ValueError):
    """Safe exception whose message never contains the submitted cookie."""


def parse_cookie_header(raw_cookie: str) -> CookieHeader:
    """Validate a Cookie request-header value without persisting or logging it."""
    if not isinstance(raw_cookie, str) or not raw_cookie.strip():
        raise CookieFormatError("Enter one or more Cookie name=value pairs.")
    if any(ord(character) < 32 or ord(character) == 127 for character in raw_cookie):
        raise CookieFormatError("Cookie headers cannot contain control characters.")

    normalized_pairs: list[str] = []
    for raw_pair in raw_cookie.split(";"):
        pair = raw_pair.strip()
        if not pair or "=" not in pair:
            raise CookieFormatError("Each Cookie item must use name=value syntax.")
        name, value = pair.split("=", 1)
        name = name.strip()
        value = value.strip()
        if not COOKIE_NAME.fullmatch(name):
            raise CookieFormatError("A Cookie name contains unsupported characters.")
        if ";" in value or any(ord(character) < 32 or ord(character) == 127 for character in value):
            raise CookieFormatError("A Cookie value contains unsupported characters.")
        if any(character.isspace() for character in value) and not (
            len(value) >= 2 and value[0] == value[-1] == '"'
        ):
            raise CookieFormatError("Unquoted Cookie values cannot contain whitespace.")
        normalized_pairs.append(f"{name}={value}")

    return CookieHeader(value="; ".join(normalized_pairs), pair_count=len(normalized_pairs))


def build_ui_cookie_header(
    primary_value: str,
    additional_names: Iterable[str] = (),
    additional_values: Iterable[str] = (),
) -> CookieHeader:
    """Compose the simple web form into the legacy internal Cookie header model."""
    if not isinstance(primary_value, str) or not primary_value.strip():
        raise CookieFormatError("Enter your ICPAU session cookie.")

    names = list(additional_names)
    values = list(additional_values)
    if len(names) != len(values):
        raise CookieFormatError("Enter both the cookie name and value.")

    pairs = [(PRIMARY_SESSION_COOKIE_NAME, primary_value.strip())]
    for name, value in zip(names, values, strict=True):
        if not name.strip() or not value.strip():
            raise CookieFormatError("Enter both the cookie name and value.")
        pairs.append((name.strip(), value.strip()))

    try:
        return parse_cookie_header("; ".join(f"{name}={value}" for name, value in pairs))
    except CookieFormatError as exc:
        if len(pairs) == 1:
            raise CookieFormatError("Enter a valid ICPAU session cookie.") from exc
        raise CookieFormatError("Enter valid cookie names and values.") from exc


def response_looks_like_login(content: bytes, final_url: str) -> bool:
    lower_content = content.lower()
    lower_path = urllib.parse.urlsplit(final_url).path.lower()
    return any(term in lower_content for term in LOGIN_TERMS) or any(
        marker in lower_path for marker in ("/login", "/signin", "/sign-in")
    )


class AuthenticationService:
    """Validate a supplied Cookie against the portal without retaining it."""

    def __init__(
        self,
        *,
        validation_url: str = AUTH_CHECK_URL,
        opener: object | None = None,
        timeout: float = 20.0,
        allowed_hosts: Iterable[str] = ALLOWED_HOSTS,
        require_https: bool = True,
    ) -> None:
        self.allowed_hosts = frozenset(allowed_hosts)
        self.require_https = require_https
        self.validation_url = normalize_url(
            validation_url,
            allowed_hosts=self.allowed_hosts,
            require_https=require_https,
        )
        self.opener = opener or urllib.request.build_opener(
            RestrictedRedirectHandler(
                allowed_hosts=self.allowed_hosts,
                require_https=require_https,
            )
        )
        self.timeout = timeout

    def validate(self, raw_cookie: str) -> AuthenticationResult:
        try:
            cookie = parse_cookie_header(raw_cookie)
        except CookieFormatError as exc:
            return AuthenticationResult(AuthenticationStatus.INVALID_FORMAT, message=str(exc))

        request = urllib.request.Request(
            self.validation_url,
            headers={"Cookie": cookie.value, "User-Agent": USER_AGENT, "Accept": "text/html,*/*;q=0.8"},
        )
        try:
            with self.opener.open(request, timeout=self.timeout) as response:  # type: ignore[attr-defined]
                status = int(getattr(response, "status", response.getcode()))
                final_url = response.geturl()
                validate_target_url(
                    final_url,
                    allowed_hosts=self.allowed_hosts,
                    require_https=self.require_https,
                )
                body = response.read(65536)
                if status in (401, 403) or response_looks_like_login(body, final_url):
                    return AuthenticationResult(
                        AuthenticationStatus.AUTH_FAILED,
                        http_status=status,
                        message="The ICPAU session/cookie was rejected.",
                    )
                if 200 <= status < 300:
                    return AuthenticationResult(
                        AuthenticationStatus.VALID,
                        http_status=status,
                        message="Authentication successful.",
                    )
                return AuthenticationResult(
                    AuthenticationStatus.PORTAL_ERROR,
                    http_status=status,
                    message="The ICPAU portal returned an unexpected response.",
                )
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                return AuthenticationResult(
                    AuthenticationStatus.AUTH_FAILED,
                    http_status=exc.code,
                    message="The ICPAU session/cookie was rejected.",
                )
            return AuthenticationResult(
                AuthenticationStatus.PORTAL_ERROR,
                http_status=exc.code,
                message="The ICPAU portal returned an unexpected response.",
            )
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException):
            return AuthenticationResult(
                AuthenticationStatus.NETWORK_ERROR,
                message="The ICPAU portal could not be reached.",
            )
        except (UnsafeUrlError, OSError, ValueError):
            return AuthenticationResult(
                AuthenticationStatus.PORTAL_ERROR,
                message="The ICPAU portal response failed a safety check.",
            )
