"""Deterministic safety audit for built ICPAU Corpus Tool wheels."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path, PurePosixPath


PROHIBITED_SUFFIXES = {".pdf", ".zip", ".jpg", ".jpeg", ".doc", ".docx", ".part"}
PROHIBITED_NAMES = {".env", "cookie.txt"}
PROHIBITED_DIRECTORIES = {
    ".git", ".venv", "corpus", "corpora", "download", "downloads", "output",
    "outputs", "runs", "run_outputs", "freezes", "historical_freezes",
}
PROHIBITED_CONTENT = (
    b"ICPAU_" + b"RAG_Prep",
    b"ICPAU_" + b"All_Downloads",
    b"D:" + b"\\PROJECT_FILES",
    b"mmungu" + b"feni",
)
HISTORICAL_RUN_ID = re.compile(rb"RUN_[0-9]{8,}")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def inspect_wheel(path: Path) -> dict[str, object]:
    """Return a secret-free inventory and prohibited-payload result for one wheel."""
    wheel = Path(path).resolve()
    prohibited: list[dict[str, str]] = []
    uncompressed_size = 0
    with zipfile.ZipFile(wheel, "r") as archive:
        members = [member for member in archive.infolist() if not member.is_dir()]
        for member in members:
            member_path = PurePosixPath(member.filename)
            normalized_parts = {part.casefold() for part in member_path.parts}
            reason = ""
            if member_path.suffix.casefold() in PROHIBITED_SUFFIXES:
                reason = "PROHIBITED_SUFFIX"
            elif member_path.name.casefold() in PROHIBITED_NAMES:
                reason = "PROHIBITED_SECRET_FILENAME"
            elif normalized_parts.intersection(PROHIBITED_DIRECTORIES):
                reason = "PROHIBITED_DIRECTORY"
            data = archive.read(member)
            uncompressed_size += len(data)
            if not reason and any(token in data for token in PROHIBITED_CONTENT):
                reason = "DEVELOPER_PATH_OR_USERNAME"
            if not reason and HISTORICAL_RUN_ID.search(data):
                reason = "HISTORICAL_RUN_ID"
            if reason:
                prohibited.append({"path": member.filename, "reason": reason})
    return {
        "wheel": wheel.name,
        "wheel_size": wheel.stat().st_size,
        "wheel_sha256": sha256_file(wheel),
        "contained_file_count": len(members),
        "contained_uncompressed_size": uncompressed_size,
        "prohibited_package_payloads": prohibited,
        "passed": not prohibited,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit a built wheel for prohibited release payloads.")
    parser.add_argument("wheel", type=Path)
    result = inspect_wheel(parser.parse_args(argv).wheel)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
