"""Complete physical-file inventory and reconciled collection reporting."""

from __future__ import annotations

import csv
import hashlib
import json
import os
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any

from .archive_extractor import ExtractionOutcome
from .file_validation import sha256_file


INVENTORY_FIELDS = (
    "inventory_id", "relative_path", "file_name", "extension", "size_bytes", "sha256",
    "origin", "source_url", "source_catalogue_record_id", "parent_archive_relative_path",
    "parent_archive_sha256", "archive_member_chain", "archive_member_path", "qualification", "material_category", "run_id",
)


def _atomic(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + ".part")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _csv_bytes(rows: list[dict[str, Any]]) -> bytes:
    import io
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=INVENTORY_FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def build_complete_inventory(run_directory: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    directory = Path(run_directory).resolve()
    output_root = directory.parents[2]
    state = json.loads((directory / "collection_state.json").read_text(encoding="utf-8"))
    if state.get("state") not in {"COMPLETED", "COMPLETED_WITH_FAILURES"}:
        raise ValueError("Complete inventory requires a finished collection run.")
    rows: list[dict[str, Any]] = []
    for item in state["items"]:
        if item["state"] not in {"DOWNLOADED_VALID", "EXISTS_VALID"}:
            continue
        relative = item["destination_relative_path"]
        path = output_root / PurePosixPath(relative)
        if path.is_file():
            rows.append(_inventory_row(
                relative, path, "DOWNLOADED_SOURCE", state["run_id"],
                source_url=item["source_url"], source_id=item["record_id"],
                qualification=item["qualification"], category=item["material_category"],
            ))
    manifest_path = directory / "extraction_manifest.csv"
    manifest = []
    if manifest_path.exists():
        extraction_state = json.loads((directory / "extraction_state.json").read_text(encoding="utf-8"))
        if extraction_state.get("state") != "COMPLETED":
            raise ValueError("Complete inventory requires completed archive extraction.")
        with manifest_path.open(encoding="utf-8", newline="") as handle:
            manifest = list(csv.DictReader(handle))
    for member in manifest:
        if member["extraction_outcome"] not in {ExtractionOutcome.EXTRACTED_VALID.value, ExtractionOutcome.EXISTS_VALID.value}:
            continue
        relative = member["local_relative_path"]
        path = output_root / PurePosixPath(relative)
        if path.is_file():
            rows.append(_inventory_row(
                relative, path,
                "NESTED_EXTRACTED_MEMBER" if int(member["nested_depth"]) > 0 else "EXTRACTED_MEMBER",
                state["run_id"], source_url=member["source_url"], source_id=member["source_catalogue_record_id"],
                parent_relative=member["root_archive_relative_path"], parent_sha=member["archive_sha256"],
                member_chain=member.get("archive_member_chain", ""), member_path=member["member_path"], qualification=member["qualification"],
                category=member["material_category"],
            ))
    rows.sort(key=lambda row: row["relative_path"].casefold())
    inventory_bytes = _csv_bytes(rows)
    inventory_path = directory / "complete_file_inventory.csv"
    if inventory_path.exists() and inventory_path.read_bytes() != inventory_bytes:
        raise FileExistsError("Completed run inventory is immutable and differs from the rebuilt inventory.")
    _atomic(inventory_path, inventory_bytes)
    _atomic(output_root / "_metadata" / "complete_file_inventory_latest.csv", inventory_bytes)
    report = _build_report(state, rows, manifest)
    _atomic(directory / "complete_collection_report.json", (json.dumps(report, indent=2, sort_keys=True) + "\n").encode())
    _atomic(directory / "complete_collection_report.txt", _report_text(report).encode())
    return rows, report


def _inventory_row(relative, path, origin, run_id, *, source_url="", source_id="", parent_relative="", parent_sha="", member_chain="", member_path="", qualification="", category=""):
    digest = sha256_file(path)
    identity = hashlib.sha256(f"{relative}\x1f{digest}\x1f{origin}".encode()).hexdigest()[:24]
    return {
        "inventory_id": "inv_" + identity, "relative_path": relative,
        "file_name": path.name, "extension": path.suffix.lower(), "size_bytes": path.stat().st_size,
        "sha256": digest, "origin": origin, "source_url": source_url,
        "source_catalogue_record_id": source_id, "parent_archive_relative_path": parent_relative,
        "parent_archive_sha256": parent_sha, "archive_member_chain": member_chain, "archive_member_path": member_path,
        "qualification": qualification, "material_category": category, "run_id": run_id,
    }


def _build_report(state, inventory, manifest):
    source = [row for row in inventory if row["origin"] == "DOWNLOADED_SOURCE"]
    extracted = [row for row in inventory if row["origin"] != "DOWNLOADED_SOURCE"]
    outcomes = Counter(row["extraction_outcome"] for row in manifest)
    roots = {row["root_archive_relative_path"] for row in manifest if row["root_archive_relative_path"]}
    return {
        "run_id": state["run_id"],
        "catalogue_references": state["catalogue_reference_count"],
        "included_catalogue_references": state["included_reference_count"],
        "unique_planned_downloads": len(state["items"]),
        "downloaded_source_files": len(source),
        "source_files_by_extension": dict(sorted(Counter(row["extension"] or "<none>" for row in source).items())),
        "archives_retained": sum(row["extension"] == ".zip" for row in source),
        "archives_processed": len(roots),
        "nested_archives_discovered": outcomes[ExtractionOutcome.NESTED_ARCHIVE_EXTRACTED.value],
        "target_members_extracted": len(extracted),
        "non_target_members_skipped": outcomes[ExtractionOutcome.SKIPPED_NON_TARGET.value],
        "review_members": outcomes[ExtractionOutcome.REVIEW_REQUIRED.value],
        "extraction_failures": sum(outcomes[name] for name in (
            ExtractionOutcome.INVALID_ARCHIVE.value, ExtractionOutcome.UNSAFE_MEMBER_PATH.value,
            ExtractionOutcome.SAFETY_LIMIT_EXCEEDED.value, ExtractionOutcome.EXTRACTION_FAILED.value,
        )),
        "complete_physical_collection_files": len(inventory),
        "complete_files_by_extension": dict(sorted(Counter(row["extension"] or "<none>" for row in inventory).items())),
        "complete_bytes": sum(int(row["size_bytes"]) for row in inventory),
    }


def _report_text(report):
    lines = [
        "COMPLETE COLLECTION REPORT",
        "",
        f"Catalogue references: {report['catalogue_references']}",
        f"Included catalogue references: {report['included_catalogue_references']}",
        f"Unique planned portal downloads: {report['unique_planned_downloads']}",
        f"Downloaded source files: {report['downloaded_source_files']}",
        f"Archives retained: {report['archives_retained']}",
        f"Archives processed: {report['archives_processed']}",
        f"Nested archives discovered: {report['nested_archives_discovered']}",
        f"Target members extracted: {report['target_members_extracted']}",
        f"Non-target members skipped: {report['non_target_members_skipped']}",
        f"Review members: {report['review_members']}",
        f"Extraction failures: {report['extraction_failures']}",
        "",
        f"COMPLETE physical collection files: {report['complete_physical_collection_files']}",
        f"Complete bytes: {report['complete_bytes']}",
        "",
        "Catalogue references, unique portal downloads, and complete physical files are distinct counts.",
    ]
    return "\n".join(lines) + "\n"
