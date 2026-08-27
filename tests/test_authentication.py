import logging
import urllib.error

import pytest

from icpau_corpus.authentication import (
    AuthenticationService,
    CookieFormatError,
    build_ui_cookie_header,
    parse_cookie_header,
)
from icpau_corpus.models import AuthenticationStatus


class FakeResponse:
    def __init__(self, body=b"portal", status=200, url="https://icpauportal.com/online/downloads"):
        self.body = body
        self.status = status
        self.url = url
        self.headers = {"Content-Type": "text/html"}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def getcode(self):
        return self.status

    def geturl(self):
        return self.url

    def read(self, size=-1):
        return self.body[:size]


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.requests = []

    def open(self, request, timeout):
        self.requests.append(request)
        if self.error:
            raise self.error
        return self.response


def service(opener):
    return AuthenticationService(opener=opener)


def test_valid_single_cookie_pair() -> None:
    cookie = parse_cookie_header("session=value")
    assert cookie.pair_count == 1
    assert cookie.value == "session=value"
    assert "session=value" not in repr(cookie)


def test_valid_multiple_cookie_pairs() -> None:
    cookie = parse_cookie_header("session=abc==; route=node-1")
    assert cookie.pair_count == 2
    assert cookie.value == "session=abc==; route=node-1"


def test_bare_primary_ui_value_becomes_named_session_cookie() -> None:
    cookie = build_ui_cookie_header("abc123")
    assert cookie.pair_count == 1
    assert cookie.value == "icpau_portal_session=abc123"


def test_ui_additional_cookie_preserves_two_pair_header_semantics() -> None:
    cookie = build_ui_cookie_header("abc123", ["route"], ["node-1"])
    assert cookie.pair_count == 2
    assert cookie.value == "icpau_portal_session=abc123; route=node-1"


@pytest.mark.parametrize(("names", "values"), [(["route"], [""]), ([""], ["node-1"]), (["route"], [])])
def test_ui_incomplete_additional_cookie_is_rejected(names, values) -> None:
    with pytest.raises(CookieFormatError, match="Enter both the cookie name and value"):
        build_ui_cookie_header("abc123", names, values)


@pytest.mark.parametrize("value", ["", "token-only", "=value", "a=b;;c=d", "a=b\r\nc=d", "a=not quoted"])
def test_malformed_cookie_rejected(value) -> None:
    with pytest.raises(CookieFormatError) as raised:
        parse_cookie_header(value)
    if value:
        assert value not in str(raised.value)


def test_authentication_valid() -> None:
    opener = FakeOpener(FakeResponse(b"<html>Downloads catalogue</html>"))
    result = service(opener).validate("session=secret")
    assert result.status is AuthenticationStatus.VALID
    assert opener.requests[0].get_header("Cookie") == "session=secret"


def test_authentication_legacy_full_header_parser_remains_supported() -> None:
    opener = FakeOpener(FakeResponse())
    result = service(opener).validate("session=legacy; route=node-1")
    assert result.status is AuthenticationStatus.VALID
    assert opener.requests[0].get_header("Cookie") == "session=legacy; route=node-1"


def test_authentication_rejection_from_login_page() -> None:
    result = service(FakeOpener(FakeResponse(b'<input type="password">'))).validate("session=secret")
    assert result.status is AuthenticationStatus.AUTH_FAILED


def test_authentication_network_error_is_distinct() -> None:
    result = service(FakeOpener(error=urllib.error.URLError("offline"))).validate("session=secret")
    assert result.status is AuthenticationStatus.NETWORK_ERROR


def test_authentication_portal_error_is_distinct() -> None:
    result = service(FakeOpener(FakeResponse(status=500))).validate("session=secret")
    assert result.status is AuthenticationStatus.PORTAL_ERROR


def test_cookie_never_logged(caplog) -> None:
    secret = "session=do-not-log-this"
    with caplog.at_level(logging.DEBUG):
        service(FakeOpener(error=urllib.error.URLError(secret))).validate(secret)
    assert secret not in caplog.text
