"""Console entry point for the local application."""

import argparse
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

import uvicorn


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Start the local ICPAU Corpus Tool.")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Bind host (default: 127.0.0.1).")
    parser.add_argument("--port", default=DEFAULT_PORT, type=int, help="Bind port (default: 8765).")
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser automatically.")
    return parser


def port_is_available(host: str, port: int) -> bool:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((host, port))
    except OSError:
        return False
    return True


def open_browser_when_ready(url: str, attempts: int = 50) -> None:
    """Open only after the local server responds, without blocking startup."""
    for _ in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=0.5):
                webbrowser.open(url)
                return
        except (OSError, urllib.error.URLError):
            time.sleep(0.1)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not (1 <= args.port <= 65535):
        print("Error: port must be between 1 and 65535.", file=sys.stderr)
        return 2
    if not port_is_available(args.host, args.port):
        print(
            f"Error: {args.host}:{args.port} is already in use. "
            "Stop the other service or choose another port with --port.",
            file=sys.stderr,
        )
        return 1

    url = f"http://{args.host}:{args.port}"
    print(f"Starting ICPAU Corpus Tool at {url}")
    if not args.no_browser:
        threading.Thread(target=open_browser_when_ready, args=(url,), daemon=True).start()
    uvicorn.run("icpau_corpus.app:app", host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

