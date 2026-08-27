import logging

from fastapi.testclient import TestClient

from icpau_corpus import app as app_module
from icpau_corpus.models import AuthenticationResult, AuthenticationStatus
from icpau_corpus.paths import PROJECT_ROOT


client = TestClient(app_module.app)


def test_home_route_returns_200() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "ICPAU Corpus Tool" in response.text
    assert 'type="password"' in response.text
    assert "Planning: READY" in response.text
    assert "Download orchestration: IMPLEMENTED" in response.text
    assert "Archive extraction: IMPLEMENTED" in response.text
    assert "Live execution: NOT ENABLED" in response.text
    assert "Start Collection — Not Enabled Yet" in response.text
    assert 'disabled aria-disabled="true"' in response.text


def test_validate_cookie_ui_uses_service_without_echo_or_log(monkeypatch, caplog) -> None:
    secret = "highly-sensitive-cookie-value"
    submitted = []

    class Service:
        def validate(self, value):
            submitted.append(value)
            return AuthenticationResult(
                AuthenticationStatus.VALID,
                http_status=200,
                message="Authentication successful.",
            )

    monkeypatch.setattr(app_module, "authentication_service", Service())
    before = {
        path.relative_to(PROJECT_ROOT): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in PROJECT_ROOT.rglob("*")
        if path.is_file()
        and not {".venv", ".git", "__pycache__", ".pytest_cache"}.intersection(path.parts)
    }
    with caplog.at_level(logging.DEBUG):
        response = client.post(
            "/validate-cookie",
            data={"session_cookie": secret, "output_directory": "D:\\external-corpus"},
        )
    after = {
        path.relative_to(PROJECT_ROOT): (path.stat().st_size, path.stat().st_mtime_ns)
        for path in PROJECT_ROOT.rglob("*")
        if path.is_file()
        and not {".venv", ".git", "__pycache__", ".pytest_cache"}.intersection(path.parts)
    }
    assert response.status_code == 200
    assert secret not in response.text
    assert secret not in caplog.text
    assert after == before
    assert submitted == [secret]
    assert "VALID" in response.text
    assert "Authentication successful" in response.text


def test_validate_cookie_ui_renders_structured_rejection(monkeypatch) -> None:
    class Service:
        def validate(self, value):
            return AuthenticationResult(
                AuthenticationStatus.AUTH_FAILED,
                http_status=403,
                message="The ICPAU session/cookie was rejected.",
            )

    monkeypatch.setattr(app_module, "authentication_service", Service())
    secret = "name=actual-secret-123"
    response = client.post("/validate-cookie", data={"session_cookie": secret})
    assert response.status_code == 200
    assert "AUTH_FAILED" in response.text
    assert secret not in response.text


def test_preview_requires_local_catalogue_but_not_cookie(tmp_path) -> None:
    fixture = PROJECT_ROOT / "tests" / "fixtures" / "catalogue_pass3.json"
    response = client.post(
        "/preview",
        data={"output_directory": str(tmp_path / "external"), "catalogue_file": str(fixture)},
    )
    assert response.status_code == 200
    assert "NO FILES HAVE BEEN DOWNLOADED" in response.text
    assert "Catalogue records</dt><dd>10" in response.text
    assert "Included</dt><dd>5" in response.text
    assert "Excluded</dt><dd>4" in response.text
    assert "Review</dt><dd>1" in response.text
    assert "Unique URLs to download</dt><dd>4" in response.text
    assert "COLLECTION NOT READY" in response.text
    assert "Start Collection — Not Enabled Yet" in response.text
    assert 'disabled aria-disabled="true"' in response.text
