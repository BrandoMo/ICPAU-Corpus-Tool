from pathlib import Path

from icpau_corpus.paths import PROJECT_ROOT


def test_gitignore_has_required_data_safety_patterns() -> None:
    patterns = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    required = {
        ".venv/",
        ".env",
        "cookie.txt",
        "*.pdf",
        "*.zip",
        "*.part",
        "downloads/",
        "corpus/",
        "output/",
        "runs/",
        "*.sqlite",
        "*.db",
        "__pycache__/",
    }
    assert required <= set(patterns)


def test_repository_contains_no_corpus_payload_files() -> None:
    forbidden_suffixes = {".pdf", ".zip", ".part", ".sqlite", ".sqlite3", ".db"}
    payloads = [
        path
        for path in PROJECT_ROOT.rglob("*")
        if path.is_file() and path.suffix.lower() in forbidden_suffixes
    ]
    assert payloads == []
