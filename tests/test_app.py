import logging
from pathlib import Path

from fastapi.testclient import TestClient

from icpau_corpus.app import app
from icpau_corpus.paths import PROJECT_ROOT


client = TestClient(app)


def test_home_route_returns_200() -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "ICPAU Corpus Tool" in response.text
    assert 'type="password"' in response.text


def test_cookie_placeholder_does_not_echo_or_log_cookie(caplog) -> None:
    secret = "highly-sensitive-cookie-value"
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
    assert "not implemented" in response.text
