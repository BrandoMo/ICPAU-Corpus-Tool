import urllib.request

import pytest

from icpau_corpus.url_encoding import RestrictedRedirectHandler, UnsafeUrlError, encode_url


def test_spaces_and_ampersand_are_encoded_in_path() -> None:
    encoded = encode_url(
        "https://icpauportal.com/files/Public Sector Accounting & Reporting.pdf"
    )
    assert encoded.endswith("/Public%20Sector%20Accounting%20%26%20Reporting.pdf")


def test_existing_percent_escape_is_not_double_encoded() -> None:
    encoded = encode_url("https://icpauportal.com/files/A%20%26%20B.pdf")
    assert "%26" in encoded
    assert "%2526" not in encoded


def test_apostrophe_is_encoded_in_path() -> None:
    encoded = encode_url("https://icpauportal.com/files/Examiner's Report.pdf")
    assert "Examiner%27s%20Report.pdf" in encoded


def test_query_ampersand_remains_structural() -> None:
    encoded = encode_url("https://icpauportal.com/file name.pdf?first=a b&second=c&d=e")
    assert encoded.endswith("file%20name.pdf?first=a%20b&second=c&d=e")


def test_redirect_handler_blocks_unapproved_host() -> None:
    handler = RestrictedRedirectHandler()
    request = urllib.request.Request("https://icpauportal.com/online/downloads")
    with pytest.raises(UnsafeUrlError):
        handler.redirect_request(request, None, 302, "Found", {}, "https://example.com/file.pdf")


def test_redirect_handler_allows_other_approved_portal_host() -> None:
    handler = RestrictedRedirectHandler()
    request = urllib.request.Request("https://icpauportal.com/online/downloads")
    redirected = handler.redirect_request(
        request,
        None,
        302,
        "Found",
        {},
        "https://www.icpauportal.com/online/downloads",
    )
    assert redirected is not None
    assert redirected.full_url.startswith("https://www.icpauportal.com/")

