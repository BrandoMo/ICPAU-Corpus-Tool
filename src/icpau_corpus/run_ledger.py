"""Deterministic, secret-free JSONL download ledgers."""

from __future__ import annotations

import json
import os
from collections.abc import Iterable
from pathlib import Path

from .models import DownloadResult


LEDGER_FIELDS = (
    "run_id",
    "source_url",
    "destination_relative_path",
    "outcome",
    "http_status",
    "size_bytes",
    "sha256",
    "validation_status",
    "error_category",
)


def ledger_record(run_id: str, output_root: Path, result: DownloadResult) -> dict[str, object]:
    try:
        relative = result.destination_path.resolve().relative_to(output_root.resolve())
    except ValueError as exc:
        raise ValueError("Ledger destinations must be inside the external output root.") from exc
    return {
        "run_id": run_id,
        "source_url": result.source_url,
        "destination_relative_path": relative.as_posix(),
        "outcome": result.outcome.value,
        "http_status": result.http_status,
        "size_bytes": result.bytes_written,
        "sha256": result.sha256,
        "validation_status": result.validation_status,
        "error_category": result.error_category,
    }


def write_run_ledger(path: Path, records: Iterable[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            unexpected = set(record) - set(LEDGER_FIELDS)
            if unexpected:
                raise ValueError("Run ledger contains unsupported fields.")
            ordered = {field: record.get(field) for field in LEDGER_FIELDS}
            handle.write(json.dumps(ordered, ensure_ascii=True, separators=(",", ":")) + "\n")
    os.replace(temporary, path)

