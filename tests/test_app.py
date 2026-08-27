import logging
import json
import re

import pytest
from fastapi.testclient import TestClient

from icpau_corpus import app as app_module
from icpau_corpus.models import AuthenticationResult, AuthenticationStatus, CookieHeader
from icpau_corpus.paths import PROJECT_ROOT
from icpau_corpus.production_workflow import ProductionCollectionWorkflow


client = TestClient(app_module.app)


@pytest.fixture(autouse=True)
def clear_memory_authentication_context():
    original_workflow = app_module.collection_workflow
    app_module.collection_workflow = ProductionCollectionWorkflow()
    app_module.authentication_context.clear()
    yield
    app_module.authentication_context.clear()
    app_module.collection_workflow = original_workflow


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
    assert "Authenticate, preview the evidence-based plan" in response.text
    assert "Start Collection" in response.text
    assert "Collection Structure" in response.text
    assert "NOT BUILT" in response.text
    assert 'disabled aria-disabled="true"' in response.text
    assert "Run Controlled Live Acceptance" not in response.text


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
    assert "Run Controlled Live Acceptance" in response.text
    assert "COLLECTION_READY = true" in response.text
    assert "CPA 5 Business Management &amp; Information Systems.pdf" in response.text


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


def test_controlled_acceptance_requires_valid_memory_context(monkeypatch) -> None:
    calls = []

    class Service:
        def run(self, cookie):
            calls.append(cookie)
            raise AssertionError("acceptance must not run")

    monkeypatch.setattr(app_module, "live_acceptance_service", Service())
    response = client.post("/run-live-acceptance")
    assert response.status_code == 200
    assert "Validate your ICPAU session cookie" in response.text
    assert calls == []


def test_explicit_controlled_acceptance_click_consumes_cookie_without_echo(monkeypatch) -> None:
    secret = "memory-only-click-secret"
    received = []

    class Service:
        def run(self, cookie):
            received.append(cookie)
            return {
                "live_acceptance": "VALID",
                "run_id": "LIVE_ACCEPTANCE_TEST",
                "attempted_sample_count": 2,
                "inventory_file_count": 2,
                "resume_transfer_count": 0,
                "samples": [],
                "output_root": "D:\\ICPAU_Corpus_Live_Acceptance\\LIVE_ACCEPTANCE_TEST",
            }

    monkeypatch.setattr(app_module, "live_acceptance_service", Service())
    app_module.authentication_context.set_valid(CookieHeader(f"icpau_portal_session={secret}", 1))
    confirmation = app_module.authentication_context.confirmation_token
    response = client.post("/run-live-acceptance", data={"acceptance_confirmation": confirmation})
    assert response.status_code == 200
    assert "LIVE_ACCEPTANCE = VALID" in response.text
    assert secret not in response.text
    assert len(received) == 1
    assert received[0].value.endswith(secret)
    assert app_module.authentication_context.is_valid is False


def test_controlled_acceptance_rejects_missing_confirmation_without_consuming_cookie(monkeypatch) -> None:
    calls = []

    class Service:
        def run(self, cookie):
            calls.append(cookie)
            raise AssertionError("acceptance must not run without explicit confirmation")

        def preview(self):
            return {"collection_ready": True, "authorized_count": 2, "maximum_count": 3, "samples": []}

    monkeypatch.setattr(app_module, "live_acceptance_service", Service())
    app_module.authentication_context.set_valid(CookieHeader("icpau_portal_session=still-memory-only", 1))
    response = client.post("/run-live-acceptance")
    assert response.status_code == 200
    assert "Use the displayed controlled acceptance button" in response.text
    assert calls == []
    assert app_module.authentication_context.is_valid is True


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
    assert "Start Collection" in response.text
    assert 'disabled aria-disabled="true"' in response.text


def ready_catalogue(tmp_path):
    source = tmp_path / "ready-catalogue.json"
    source.write_text(json.dumps([{
        "text": "Students",
        "nodes": [{"text": "PAST PAPERS", "nodes": [{"text": "CPA", "nodes": [
            {"text": "CPA Paper 1.pdf", "href": "https://icpauportal.com/generated/paper-1.pdf"},
            {"text": "CPA Paper 2.pdf", "href": "https://icpauportal.com/generated/paper-2.pdf"},
        ]}]}],
    }]), encoding="utf-8")
    return source


def button_tag(response_text, action):
    match = re.search(rf'<button[^>]+formaction="{re.escape(action)}"[^>]*>', response_text)
    assert match is not None
    return match.group(0)


def test_start_enabled_only_after_valid_auth_and_ready_preview(monkeypatch, tmp_path) -> None:
    class Service:
        def validate(self, value):
            return AuthenticationResult(AuthenticationStatus.VALID, message="Authentication successful.")

    monkeypatch.setattr(app_module, "authentication_service", Service())
    catalogue = ready_catalogue(tmp_path)
    output = tmp_path / "external"
    unauthenticated = client.post(
        "/preview",
        data={"output_directory": str(output), "catalogue_file": str(catalogue)},
    )
    assert "disabled" in button_tag(unauthenticated.text, "/prepare-start")
    authenticated = client.post(
        "/validate-cookie",
        data={
            "session_cookie_value": "ui-secret",
            "output_directory": str(output),
            "catalogue_file": str(catalogue),
        },
    )
    assert "disabled" not in button_tag(authenticated.text, "/prepare-start")


def test_start_confirmation_is_separate_and_does_not_execute(monkeypatch, tmp_path) -> None:
    class AuthService:
        def validate(self, value):
            return AuthenticationResult(AuthenticationStatus.VALID, message="Authentication successful.")

    monkeypatch.setattr(app_module, "authentication_service", AuthService())
    catalogue = ready_catalogue(tmp_path)
    output = tmp_path / "external"
    client.post("/validate-cookie", data={"session_cookie_value": "secret"})
    preview = client.post("/preview", data={"output_directory": str(output), "catalogue_file": str(catalogue)})
    token = re.search(r'formaction="/prepare-start" name="start_token" value="([^"]+)"', preview.text).group(1)
    confirmation = client.post("/prepare-start", data={"start_token": token})
    assert "Confirm collection start" in confirmation.text
    assert "Start 2-file collection" in confirmation.text
    assert not list(output.rglob("collection_state.json"))


def test_invalid_repository_output_keeps_start_disabled(tmp_path) -> None:
    response = client.post(
        "/preview",
        data={"output_directory": str(PROJECT_ROOT / "unsafe-output"), "catalogue_file": str(ready_catalogue(tmp_path))},
    )
    assert "outside this repository and protected workspaces" in response.text
    assert "disabled" in button_tag(response.text, "/prepare-start")


def test_progress_endpoint_is_responsive_without_run() -> None:
    response = client.get("/api/collection-progress")
    assert response.status_code == 200
    assert response.json() == {"available": False, "active": False, "phase": "DOWNLOAD"}
