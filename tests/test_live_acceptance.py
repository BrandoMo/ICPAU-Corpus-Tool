import json
import urllib.request
from pathlib import Path

import pytest

from icpau_corpus.live_acceptance import (
    AUTHORIZED_SAMPLES,
    LiveAcceptanceService,
    MAX_LIVE_ACCEPTANCE_DOWNLOADS,
)
from icpau_corpus.models import CookieHeader, DownloadOutcome, DownloadResult


COOKIE = CookieHeader("icpau_portal_session=acceptance-secret-value", 1)


class RecordingDownloader:
    def __init__(self, failure: DownloadOutcome | None = None) -> None:
        self.calls = []
        self.failure = failure

    def __call__(self, source_url, destination, cookie):
        self.calls.append((source_url, destination, cookie))
        if self.failure is not None:
            outcome = self.failure
            self.failure = None
            return DownloadResult(
                source_url,
                destination,
                outcome,
                http_status=403 if outcome is DownloadOutcome.AUTH_FAILED else 500,
                error_category=outcome.value,
                error_message="sanitized controlled failure",
            )
        content = b"%PDF-1.4\ncontrolled acceptance fixture\n%%EOF\n"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        return DownloadResult(
            source_url,
            destination,
            DownloadOutcome.DOWNLOADED_VALID,
            http_status=200,
            bytes_written=len(content),
            sha256="a" * 64,
            validation_status="PDF_VALID_BASIC",
        )


def test_preview_is_collection_ready_and_exactly_two_predeclared_pdfs(tmp_path) -> None:
    service = LiveAcceptanceService(output_base=tmp_path / "acceptance", reference_workspaces=())
    preview = service.preview()
    assert preview["collection_ready"] is True
    assert preview["authorized_count"] == 2
    assert preview["maximum_count"] == MAX_LIVE_ACCEPTANCE_DOWNLOADS == 3
    assert all(sample["filename"].endswith(".pdf") for sample in preview["samples"])
    assert any("&" in sample["portal_path"] for sample in preview["samples"])


def test_backend_rejects_more_than_three_samples(tmp_path) -> None:
    with pytest.raises(ValueError, match="1 to 3"):
        LiveAcceptanceService(
            output_base=tmp_path / "acceptance",
            samples=AUTHORIZED_SAMPLES + AUTHORIZED_SAMPLES,
            reference_workspaces=(),
        )


def test_controlled_run_uses_production_runner_resume_inventory_and_no_network(monkeypatch, tmp_path) -> None:
    network_calls = 0

    def forbidden_network(*args, **kwargs):
        nonlocal network_calls
        network_calls += 1
        raise AssertionError("offline acceptance test must not open the network")

    monkeypatch.setattr(urllib.request, "urlopen", forbidden_network)
    reference = tmp_path / "reference"
    reference.mkdir()
    (reference / "evidence.txt").write_text("unchanged", encoding="utf-8")
    downloader = RecordingDownloader()
    service = LiveAcceptanceService(
        output_base=tmp_path / "acceptance",
        downloader=downloader,
        reference_workspaces=(reference,),
    )

    report = service.run(COOKIE)

    assert network_calls == 0
    assert len(downloader.calls) == 2
    assert report["authorized_sample_count"] == report["attempted_sample_count"] == 2
    assert [item["outcome"] for item in report["samples"]] == ["DOWNLOADED_VALID", "DOWNLOADED_VALID"]
    assert [item["outcome"] for item in report["resume_results"]] == ["EXISTS_VALID", "EXISTS_VALID"]
    assert report["resume_transfer_count"] == 0
    assert report["inventory_file_count"] == 2
    assert report["ampersand_live_result"]["contains_single_percent_26"] is True
    assert report["ampersand_live_result"]["download_outcome"] == "DOWNLOADED_VALID"
    assert report["secret_leak_detected"] is False
    assert report["reference_workspace_integrity"] == "UNCHANGED"
    assert report["start_collection_enabled"] is False
    assert report["full_collection_executed"] is False
    assert report["live_acceptance"] == "VALID"
    root = Path(report["output_root"])
    persisted = json.loads((root / "live_acceptance_report.json").read_text(encoding="utf-8"))
    assert persisted["label"] == "LIVE ACCEPTANCE SAMPLE"
    assert COOKIE.value not in "".join(
        path.read_text(encoding="utf-8", errors="ignore") for path in root.rglob("*") if path.is_file()
    )


def test_failure_stops_without_requesting_second_sample(tmp_path) -> None:
    downloader = RecordingDownloader(DownloadOutcome.AUTH_FAILED)
    service = LiveAcceptanceService(
        output_base=tmp_path / "acceptance",
        downloader=downloader,
        reference_workspaces=(),
    )
    report = service.run(COOKIE)
    assert len(downloader.calls) == 1
    assert report["attempted_sample_count"] == 1
    assert report["samples"][0]["outcome"] == "AUTH_FAILED"
    assert report["resume_results"] == []
    assert report["live_acceptance"] == "INVALID"
