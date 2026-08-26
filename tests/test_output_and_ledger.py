import json

import pytest

from icpau_corpus.models import DownloadOutcome, DownloadResult
from icpau_corpus.paths import UnsafeOutputRootError, prepare_output_layout
from icpau_corpus.run_ledger import ledger_record, write_run_ledger


def test_external_output_root_layout(tmp_path) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    layout = prepare_output_layout(tmp_path / "external", project_root=repository)
    assert layout.corpus.is_dir()
    assert layout.runs.is_dir()
    assert layout.runs == layout.root / "_metadata" / "runs"


@pytest.mark.parametrize("suffix", ["", "output", "nested/corpus"])
def test_repository_directory_rejected_as_output_root(tmp_path, suffix) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    candidate = repository / suffix if suffix else repository
    with pytest.raises(UnsafeOutputRootError):
        prepare_output_layout(candidate, project_root=repository)


def test_ledger_is_deterministic_and_contains_no_cookie(tmp_path) -> None:
    output_root = tmp_path / "external"
    destination = output_root / "corpus" / "fixture.pdf"
    result = DownloadResult(
        source_url="https://icpauportal.com/files/fixture.pdf",
        destination_path=destination,
        outcome=DownloadOutcome.DOWNLOADED_VALID,
        http_status=200,
        bytes_written=42,
        validation_status="PDF_VALID_BASIC",
        sha256="a" * 64,
    )
    record = ledger_record("fixture-run", output_root, result)
    ledger = output_root / "_metadata" / "runs" / "fixture-run.jsonl"
    write_run_ledger(ledger, [record])
    text = ledger.read_text(encoding="utf-8")
    parsed = json.loads(text)
    assert parsed["destination_relative_path"] == "corpus/fixture.pdf"
    assert "cookie" not in text.lower()
    assert "authorization" not in text.lower()
    assert not ledger.with_name(ledger.name + ".part").exists()
