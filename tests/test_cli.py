from icpau_corpus import cli


def test_cli_entrypoint_starts_uvicorn_without_browser(monkeypatch) -> None:
    called = {}

    monkeypatch.setattr(cli, "port_is_available", lambda host, port: True)
    monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kwargs: called.update(app=app, **kwargs))

    assert cli.main(["--no-browser", "--port", "8766"]) == 0
    assert called == {
        "app": "icpau_corpus.app:app",
        "host": "127.0.0.1",
        "port": 8766,
        "log_level": "info",
    }


def test_cli_reports_port_in_use(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cli, "port_is_available", lambda host, port: False)
    assert cli.main(["--no-browser"]) == 1
    assert "already in use" in capsys.readouterr().err


def test_browser_launches_after_server_response(monkeypatch) -> None:
    opened = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr(cli.urllib.request, "urlopen", lambda url, timeout: Response())
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: opened.append(url))
    cli.open_browser_when_ready("http://127.0.0.1:8765", attempts=1)
    assert opened == ["http://127.0.0.1:8765"]

