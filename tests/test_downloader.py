import hashlib
import io
import urllib.error
import zipfile

from icpau_corpus.authentication import parse_cookie_header
from icpau_corpus.downloader import download_file
from icpau_corpus.file_validation import validate_file
from icpau_corpus.models import DownloadOutcome


SOURCE_URL = "https://icpauportal.com/files/known.pdf"
VALID_PDF = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


class FakeResponse:
    def __init__(self, body, *, status=200, content_type="application/pdf", url=SOURCE_URL, content_length=None):
        self.stream = io.BytesIO(body)
        self.status = status
        self.url = url
        self.headers = {"Content-Type": content_type}
        if content_length is not None:
            self.headers["Content-Length"] = str(content_length)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def getcode(self):
        return self.status

    def geturl(self):
        return self.url

    def read(self, size=-1):
        return self.stream.read(size)


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = 0

    def open(self, request, timeout):
        self.calls += 1
        if self.error:
            raise self.error
        return self.response


def cookie():
    return parse_cookie_header("session=fixture-only")


def test_valid_pdf_download_is_promoted_after_validation(tmp_path) -> None:
    destination = tmp_path / "known.pdf"
    result = download_file(SOURCE_URL, destination, cookie(), opener=FakeOpener(FakeResponse(VALID_PDF)))
    assert result.outcome is DownloadOutcome.DOWNLOADED_VALID
    assert result.bytes_written == len(VALID_PDF)
    assert result.sha256 == hashlib.sha256(VALID_PDF).hexdigest()
    assert destination.read_bytes() == VALID_PDF
    assert not destination.with_name("known.pdf.part").exists()


def test_valid_existing_pdf_returns_exists_without_network(tmp_path) -> None:
    destination = tmp_path / "known.pdf"
    destination.write_bytes(VALID_PDF)
    opener = FakeOpener(error=AssertionError("network must not be called"))
    result = download_file(SOURCE_URL, destination, cookie(), opener=opener)
    assert result.outcome is DownloadOutcome.EXISTS_VALID
    assert opener.calls == 0
    assert destination.read_bytes() == VALID_PDF


def test_http_200_zero_bytes_is_failure(tmp_path) -> None:
    result = download_file(
        SOURCE_URL,
        tmp_path / "empty.pdf",
        cookie(),
        opener=FakeOpener(FakeResponse(b"")),
    )
    assert result.outcome is DownloadOutcome.ZERO_BYTE_RESPONSE
    assert not result.destination_path.exists()


def test_html_authentication_page_is_not_a_pdf(tmp_path) -> None:
    response = FakeResponse(b"<html><form>Login <input type='password'></form></html>", content_type="text/html")
    result = download_file(SOURCE_URL, tmp_path / "auth.pdf", cookie(), opener=FakeOpener(response))
    assert result.outcome is DownloadOutcome.AUTH_FAILED
    assert result.validation_status == "AUTH_HTML_RESPONSE"


def test_non_auth_html_is_invalid_content(tmp_path) -> None:
    response = FakeResponse(b"<html>Temporary portal error</html>", content_type="text/html")
    result = download_file(SOURCE_URL, tmp_path / "error.pdf", cookie(), opener=FakeOpener(response))
    assert result.outcome is DownloadOutcome.INVALID_CONTENT
    assert not result.destination_path.exists()


def test_http_auth_failure_is_distinguished(tmp_path) -> None:
    error = urllib.error.HTTPError(SOURCE_URL, 403, "Forbidden", {}, None)
    result = download_file(SOURCE_URL, tmp_path / "auth.pdf", cookie(), opener=FakeOpener(error=error))
    assert result.outcome is DownloadOutcome.AUTH_FAILED


def test_network_failure_is_distinguished(tmp_path) -> None:
    error = urllib.error.URLError("offline")
    result = download_file(SOURCE_URL, tmp_path / "network.pdf", cookie(), opener=FakeOpener(error=error))
    assert result.outcome is DownloadOutcome.NETWORK_ERROR


def test_failed_replacement_preserves_existing_invalid_file(tmp_path) -> None:
    destination = tmp_path / "known.pdf"
    original = b"not-a-pdf"
    destination.write_bytes(original)
    response = FakeResponse(b"<html>error</html>", content_type="text/html")
    result = download_file(SOURCE_URL, destination, cookie(), opener=FakeOpener(response))
    assert result.outcome is DownloadOutcome.INVALID_CONTENT
    assert destination.read_bytes() == original


def test_valid_replacement_atomically_replaces_invalid_file(tmp_path) -> None:
    destination = tmp_path / "known.pdf"
    destination.write_bytes(b"not-a-pdf")
    result = download_file(SOURCE_URL, destination, cookie(), opener=FakeOpener(FakeResponse(VALID_PDF)))
    assert result.outcome is DownloadOutcome.DOWNLOADED_VALID
    assert destination.read_bytes() == VALID_PDF


def test_generated_zip_validation_without_extraction(tmp_path) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("generated.txt", "fixture")
    path = tmp_path / "fixture.zip"
    path.write_bytes(buffer.getvalue())
    assert validate_file(path, ".zip").status == "ZIP_CONTAINER_VALID"
    invalid = tmp_path / "invalid.zip"
    invalid.write_bytes(b"not a zip")
    assert validate_file(invalid, ".zip").status == "BAD_ZIP_CONTAINER"

