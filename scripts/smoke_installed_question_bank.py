"""Smoke-test the installed local web package without contacting external services."""

from __future__ import annotations

import threading
import time
import urllib.request

import uvicorn

from icpau_corpus.app import app


def main() -> None:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8879, log_level="critical"))
    worker = threading.Thread(target=server.run, daemon=True)
    worker.start()
    try:
        for _ in range(50):
            if server.started:
                break
            time.sleep(0.1)
        results = []
        for path in ("/", "/question-bank", "/static/styles.css"):
            with urllib.request.urlopen(f"http://127.0.0.1:8879{path}", timeout=5) as response:
                results.append((path, response.status))
        print(results)
        if any(status != 200 for _, status in results):
            raise SystemExit(1)
    finally:
        server.should_exit = True
        worker.join(5)


if __name__ == "__main__":
    main()
