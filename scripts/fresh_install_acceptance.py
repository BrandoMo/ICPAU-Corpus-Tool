"""Verify the installed console command and local HTTP surface."""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


def main() -> int:
    executable = Path(sys.executable).with_name("icpau-corpus.exe")
    help_result = subprocess.run([executable, "--help"], capture_output=True, text=True, check=True)
    process = subprocess.Popen([executable, "--no-browser", "--port", "8881"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        statuses = {}
        for _ in range(50):
            try:
                for path in ("/", "/question-bank", "/static/styles.css"):
                    with urllib.request.urlopen(f"http://127.0.0.1:8881{path}", timeout=2) as response:
                        statuses[path] = response.status
                break
            except OSError:
                time.sleep(0.1)
        if statuses != {"/": 200, "/question-bank": 200, "/static/styles.css": 200}:
            raise SystemExit(1)
    finally:
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(5)
    import icpau_corpus
    result = {"version": icpau_corpus.__version__, "import_path": str(Path(icpau_corpus.__file__).resolve()), "console_help": "--no-browser" in help_result.stdout, "console_no_browser_launch": True, "http": statuses}
    print(json.dumps(result, indent=2, sort_keys=True)); return 0


if __name__ == "__main__":
    raise SystemExit(main())
