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
    assert "ICPAU Session Cookie" in response.text
    assert "Cookie value" in response.text
    assert "+ Add another cookie" in response.text
    assert "ICPAU Cookie Header" not in response.text
    assert "name=value" not in response.text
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
            data={"session_cookie_value": secret, "output_directory": "D:\\external-corpus"},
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
    assert submitted == [f"icpau_portal_session={secret}"]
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
    secret = "actual-secret-123"
    response = client.post("/validate-cookie", data={"session_cookie_value": secret})
    assert response.status_code == 200
    assert "AUTH_FAILED" in response.text
    assert secret not in response.text


def test_validate_cookie_ui_supports_additional_named_cookie_without_echo(monkeypatch) -> None:
    primary = "primary-secret"
    additional = "additional-secret"
    submitted = []

    class Service:
        def validate(self, value):
            submitted.append(value)
            return AuthenticationResult(AuthenticationStatus.VALID, message="Authentication successful.")

    monkeypatch.setattr(app_module, "authentication_service", Service())
    response = client.post(
        "/validate-cookie",
        data={
            "session_cookie_value": primary,
            "additional_cookie_name": "route",
            "additional_cookie_value": additional,
        },
    )
    assert response.status_code == 200
    assert submitted == [f"icpau_portal_session={primary}; route={additional}"]
    assert primary not in response.text
    assert additional not in response.text


def test_validate_cookie_ui_rejects_incomplete_additional_row_before_service(monkeypatch) -> None:
    calls = []

    class Service:
        def validate(self, value):
            calls.append(value)
            raise AssertionError("authentication service must not be called")

    monkeypatch.setattr(app_module, "authentication_service", Service())
    secret = "must-not-echo"
    additional_secret = "additional-must-not-echo"
    response = client.post(
        "/validate-cookie",
        data={
            "session_cookie_value": secret,
            "additional_cookie_name": "",
            "additional_cookie_value": additional_secret,
        },
    )
    assert response.status_code == 200
    assert "INVALID_FORMAT" in response.text
    assert "Enter both the cookie name and value." in response.text
    assert "name=value" not in response.text
    assert secret not in response.text
    assert additional_secret not in response.text
    assert calls == []


def test_validate_cookie_ui_empty_primary_has_simple_message_and_no_service_call(monkeypatch) -> None:
    calls = []

    class Service:
        def validate(self, value):
            calls.append(value)
            raise AssertionError("authentication service must not be called")

    monkeypatch.setattr(app_module, "authentication_service", Service())
    response = client.post("/validate-cookie", data={"session_cookie_value": ""})
    assert response.status_code == 200
    assert "INVALID_FORMAT" in response.text
    assert "Enter your ICPAU session cookie." in response.text
    assert "name=value" not in response.text
    assert calls == []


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
