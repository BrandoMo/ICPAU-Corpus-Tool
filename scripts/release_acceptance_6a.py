"""Offline fresh-wheel acceptance driver for Pass 6A.

Run this script from an acceptance directory with that directory's wheel-only
virtual environment. It creates only generated data beneath the supplied root.
"""

from __future__ import annotations

import argparse
import http.client
import io
import json
import socket
import urllib.request
import zipfile
from pathlib import Path

import icpau_corpus
from icpau_corpus.archive_extractor import ArchiveExtractor, ArchiveSource
from icpau_corpus.catalogue import load_catalogue
from icpau_corpus.collection_runner import CollectionRunner
from icpau_corpus.inventory import build_complete_inventory
from icpau_corpus.models import CookieHeader, DownloadOutcome, DownloadResult
from icpau_corpus.planner import build_collection_plan


PDF = b"%PDF-1.4\ngenerated release fixture\n%%EOF\n"
FAKE_SECRET = "session=PASS6A-SYNTHETIC-SECRET"


def _zip_bytes(members: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return output.getvalue()


def _catalogue(path: Path, *, include_review: bool) -> None:
    past_paper_nodes = [
        {"text": "CPA", "nodes": [
            {"text": "Generated CPA One.pdf", "href": "https://example.invalid/generated/cpa-one.pdf"},
            {"text": "Generated CPA Two.pdf", "href": "https://example.invalid/generated/cpa-two.pdf"},
        ]},
        {"text": "ATD", "nodes": [
            {"text": "Generated ATD.pdf", "href": "https://example.invalid/generated/atd.pdf"},
        ]},
    ]
    if include_review:
        past_paper_nodes.append({"text": "Generated Ambiguous.bin", "href": "https://example.invalid/generated/ambiguous.bin"})
    path.write_text(json.dumps([{
        "text": "Students",
        "nodes": [{"text": "PAST PAPERS", "nodes": past_paper_nodes}],
    }]), encoding="utf-8")


class FakeDownloader:
    def __init__(self, retry_url: str) -> None:
        self.retry_url = retry_url
        self.calls: list[str] = []
        self.failed_once = False

    def __call__(self, source_url: str, destination: Path, cookie: CookieHeader) -> DownloadResult:
        self.calls.append(source_url)
        if source_url == self.retry_url and not self.failed_once:
            self.failed_once = True
            return DownloadResult(
                source_url, destination, DownloadOutcome.NETWORK_ERROR,
                error_category="NETWORK_ERROR", error_message=f"generated failure {cookie.value}",
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(PDF)
        return DownloadResult(
            source_url, destination, DownloadOutcome.DOWNLOADED_VALID,
            http_status=200, bytes_written=len(PDF), validation_status="PDF_VALID_BASIC", sha256="a" * 64,
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("acceptance_root", type=Path)
    args = parser.parse_args()
    root = args.acceptance_root.resolve()
    root.mkdir(parents=True, exist_ok=True)

    network_calls: list[str] = []

    def blocked_network(*_args, **_kwargs):
        network_calls.append("blocked")
        raise AssertionError("External network access is forbidden in Pass 6A acceptance")

    urllib.request.urlopen = blocked_network
    socket.create_connection = blocked_network
    http.client.HTTPConnection.connect = blocked_network
    http.client.HTTPSConnection.connect = blocked_network

    review_catalogue = root / "planner-review.json"
    ready_catalogue = root / "planner-ready.json"
    _catalogue(review_catalogue, include_review=True)
    _catalogue(ready_catalogue, include_review=False)
    review_plan = build_collection_plan(load_catalogue(review_catalogue))
    ready_plan = build_collection_plan(load_catalogue(ready_catalogue))
    review_summary = review_plan.summary()
    ready_summary = ready_plan.summary()
    assert (review_summary["included_references"], review_summary["excluded_references"], review_summary["review_references"]) == (2, 1, 1)
    assert review_summary["collection_ready"] is False
    assert ready_summary["collection_ready"] is True

    runner_output = root / "runner-output"
    retry_url = ready_plan.included[0].record.source_url
    downloader = FakeDownloader(retry_url)
    runner = CollectionRunner(downloader)
    run_directory = runner.create_run(ready_plan, runner_output, run_id="RUN_PASS6A_RUNNER")
    first = runner.execute(run_directory, CookieHeader(FAKE_SECRET, 1))
    assert first.state == "COMPLETED_WITH_FAILURES"
    final = CollectionRunner(downloader).resume(run_directory, CookieHeader(FAKE_SECRET, 1), plan=ready_plan)
    assert final.state == "COMPLETED"
    assert len(downloader.calls) == 3
    assert (run_directory / "download_manifest.csv").is_file()
    for artifact in run_directory.iterdir():
        if artifact.is_file():
            assert FAKE_SECRET not in artifact.read_text(encoding="utf-8", errors="ignore")

    extraction_output = root / "extraction-output"
    extraction_run = extraction_output / "_metadata" / "runs" / "RUN_PASS6A_EXTRACTION"
    extraction_run.mkdir(parents=True)
    archive_path = extraction_output / "corpus" / "Students" / "SOLUTIONS" / "generated.zip"
    archive_path.parent.mkdir(parents=True)
    nested = _zip_bytes({"CPA/nested_solution.pdf": PDF})
    archive_path.write_bytes(_zip_bytes({
        "CPA/solution.pdf": PDF,
        "ATD/excluded.pdf": PDF,
        "CPA/nested.zip": nested,
    }))
    source = ArchiveSource(
        "RUN_PASS6A_EXTRACTION", "generated_archive", "https://example.invalid/generated/archive.zip",
        archive_path.relative_to(extraction_output).as_posix(), material_category="solutions",
    )
    archive_before = archive_path.read_bytes()
    manifest = ArchiveExtractor().extract(extraction_run, [source])
    assert archive_path.read_bytes() == archive_before
    assert sum(row["extraction_outcome"] == "EXTRACTED_VALID" for row in manifest) == 2
    assert sum(row["extraction_outcome"] == "SKIPPED_NON_TARGET" for row in manifest) == 1
    assert any(row["nested_depth"] == 1 and row["member_path"] == "CPA/nested_solution.pdf" for row in manifest)
    collection_state = {
        "run_id": "RUN_PASS6A_EXTRACTION", "state": "COMPLETED",
        "catalogue_reference_count": 1, "included_reference_count": 1,
        "items": [{
            "state": "DOWNLOADED_VALID", "destination_relative_path": archive_path.relative_to(extraction_output).as_posix(),
            "source_url": source.source_url, "record_id": source.catalogue_record_id,
            "qualification": "", "material_category": "solutions",
        }],
    }
    (extraction_run / "collection_state.json").write_text(json.dumps(collection_state), encoding="utf-8")
    inventory, report = build_complete_inventory(extraction_run)
    assert {row["origin"] for row in inventory} == {"DOWNLOADED_SOURCE", "EXTRACTED_MEMBER", "NESTED_EXTRACTED_MEMBER"}
    assert report["complete_physical_collection_files"] == 3
    assert (extraction_run / "complete_collection_report.json").is_file()

    assert not network_calls
    result = {
        "package_version": icpau_corpus.__version__,
        "import_path": str(Path(icpau_corpus.__file__).resolve()),
        "planner_offline_passed": True,
        "planner_review_counts": review_summary,
        "planner_ready": ready_summary["collection_ready"],
        "runner_offline_passed": True,
        "runner_final_state": final.state,
        "runner_attempts": len(final.attempts),
        "secret_persisted": False,
        "extraction_offline_passed": True,
        "inventory_physical_files": len(inventory),
        "external_network_requests": len(network_calls),
        "output_root": str(root),
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
