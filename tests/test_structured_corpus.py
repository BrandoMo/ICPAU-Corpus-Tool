from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from icpau_corpus.historical_regression import run_historical_regression
from icpau_corpus.question_bank import QuestionBankService
from icpau_corpus.structured_corpus import (
    AssetStatus,
    IdentityEvidence,
    StructuredCorpusBuilder,
    SyllabusRegistry,
    normalize_sitting,
)


FIELDS = (
    "inventory_id", "relative_path", "file_name", "extension", "size_bytes", "sha256",
    "origin", "source_url", "source_catalogue_record_id", "parent_archive_relative_path",
    "parent_archive_sha256", "archive_member_chain", "archive_member_path", "qualification",
    "material_category", "run_id",
)


def _row(inventory_id: str, path: str, *, category: str, sha256: str | None = None) -> dict[str, str]:
    return {
        "inventory_id": inventory_id, "relative_path": path, "file_name": Path(path).name,
        "extension": ".pdf", "size_bytes": "10", "sha256": sha256 or hashlib.sha256(inventory_id.encode()).hexdigest(),
        "origin": "DOWNLOADED_SOURCE", "source_url": "https://example.invalid/file.pdf",
        "source_catalogue_record_id": inventory_id, "parent_archive_relative_path": "",
        "parent_archive_sha256": "", "archive_member_chain": "", "archive_member_path": "",
        "qualification": "CPA", "material_category": category, "run_id": "RUN_TEST",
    }


def _inventory(root: Path, rows: list[dict[str, str]]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "inventory.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        target = root / Path(row["relative_path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"%PDF-test")
    return path


def _build(root: Path, rows: list[dict[str, str]], **kwargs):
    return StructuredCorpusBuilder().build(root, _inventory(root, rows), generated_at="2026-08-27T00:00:00+00:00", **kwargs)


def _csv(root: Path, name: str) -> list[dict[str, str]]:
    with (root / "_metadata" / "structured" / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_syllabus_sensitive_paper_identity() -> None:
    registry = SyllabusRegistry.default()
    assert registry.resolve(2014, 8).paper_name == "Advanced Financial Accounting"
    assert registry.resolve(2020, 8).paper_name == "Financial Reporting"
    assert registry.resolve(2024, 8).paper_name == "Financial Management"


def test_canonical_sitting_preserves_physical_evidence() -> None:
    assert normalize_sitting(2017, "June") == ("May", "STAGGERED_ADJACENT_MONTH_COHORT_EARLIER_MONTH_PREVAILS")
    assert normalize_sitting(2022, "June") == ("June", "PHYSICAL_SITTING_RETAINED")


def test_multipart_question_papers_share_logical_exam(tmp_path: Path) -> None:
    rows = [
        _row("morning", "corpus/CPA/2021/December/CPA Paper 18 Morning.pdf", category="question_papers"),
        _row("afternoon", "corpus/CPA/2021/December/CPA Paper 18 Afternoon.pdf", category="question_papers"),
    ]
    _build(tmp_path, rows)
    documents = _csv(tmp_path, "documents.csv")
    assert len({row["logical_exam_id"] for row in documents}) == 1
    assert {row["component_type"] for row in documents} == {"MORNING_MATERIAL", "AFTERNOON_QUESTIONS"}
    assert {row["asset_status"] for row in documents} == {"PREFERRED_COMPONENT"}


def test_document_evidence_can_override_misleading_filename(tmp_path: Path) -> None:
    row = _row("misnamed", "corpus/CPA/2017/June/Auditing Paper 17.pdf", category="question_papers")
    evidence = IdentityEvidence(
        year="2017", physical_sitting="June", canonical_sitting="May", syllabus="2016", level="TPE",
        paper_number="18", paper_name="Integration of Knowledge", document_type="QUESTION_PAPER",
        component_type="MORNING_MATERIAL", identity_reason="DOCUMENT_IDENTITY_OVERRIDES_MISNAMED_SOURCE_FILENAME",
    )
    _build(tmp_path, [row], evidence_by_sha256={row["sha256"]: evidence})
    document = _csv(tmp_path, "documents.csv")[0]
    assert document["source_filename"] == "Auditing Paper 17.pdf"
    assert document["paper_number"] == "18"
    assert document["identity_reason"] == "DOCUMENT_IDENTITY_OVERRIDES_MISNAMED_SOURCE_FILENAME"


@pytest.mark.parametrize("category,document_type", [("solutions", "SOLUTION"), ("comments", "COMMENT")])
def test_companion_relationships_are_explicit(tmp_path: Path, category: str, document_type: str) -> None:
    rows = [
        _row("qp", "corpus/CPA/2024/December/CPA Paper 12.pdf", category="question_papers"),
        _row("companion", f"corpus/CPA/2024/December/CPA Paper 12 {category}.pdf", category=category),
    ]
    _build(tmp_path, rows)
    companion = next(row for row in _csv(tmp_path, "documents.csv") if row["document_type"] == document_type)
    relation = next(row for row in _csv(tmp_path, "relationships.csv") if row["source_document_id"] == companion["document_id"])
    assert relation["relationship_type"] == "COMPANION_OF"


def test_exact_duplicate_is_preserved_with_preferred_pointer(tmp_path: Path) -> None:
    digest = "a" * 64
    rows = [
        _row("one", "corpus/CPA/2022/June/CPA Paper 8.pdf", category="question_papers", sha256=digest),
        _row("two", "corpus/CPA/2022/June/copy/CPA Paper 8.pdf", category="question_papers", sha256=digest),
    ]
    _build(tmp_path, rows)
    documents = _csv(tmp_path, "documents.csv")
    duplicate = next(row for row in documents if row["asset_status"] == "EXACT_DUPLICATE")
    assert duplicate["preferred_document_id"]
    assert len(documents) == 2


def test_partial_and_alternate_evidence_is_preserved(tmp_path: Path) -> None:
    rows = [
        _row("partial", "corpus/CPA/2015/June/CPA Paper 5 solution partial.pdf", category="solutions"),
        _row("alternate", "corpus/CPA/2015/June/CPA Paper 5 solution alternate.pdf", category="solutions"),
    ]
    evidence = {
        "partial": IdentityEvidence(asset_status=AssetStatus.PARTIAL_COPY.value),
        "alternate": IdentityEvidence(asset_status=AssetStatus.ALTERNATE_COPY.value),
    }
    _build(tmp_path, rows, evidence_by_inventory_id=evidence)
    assert {row["asset_status"] for row in _csv(tmp_path, "documents.csv")} == {"PARTIAL_COPY", "ALTERNATE_COPY"}


def test_unresolved_document_enters_review_queue(tmp_path: Path) -> None:
    summary = _build(tmp_path, [_row("unknown", "corpus/mystery.pdf", category="")])
    assert summary["status"] == "REVIEW_REQUIRED"
    review = _csv(tmp_path, "review_queue.csv")
    assert len(review) == 1
    assert "YEAR_UNRESOLVED" in review[0]["reason_code"]


def test_portable_exports_are_deterministic(tmp_path: Path) -> None:
    rows = [_row("qp", "corpus/CPA/2024/December/CPA Paper 12.pdf", category="question_papers")]
    first = tmp_path / "first"
    second = tmp_path / "second"
    result_one = _build(first, rows)
    result_two = _build(second, rows)
    assert result_one["portable_exports_sha256"] == result_two["portable_exports_sha256"]
    assert not any(str(tmp_path) in path.read_text(encoding="utf-8") for path in (first / "_metadata" / "structured").glob("*.csv"))


def test_failed_rebuild_preserves_previous_valid_index(tmp_path: Path, monkeypatch) -> None:
    rows = [_row("qp", "corpus/CPA/2024/December/CPA Paper 12.pdf", category="question_papers")]
    _build(tmp_path, rows)
    summary = tmp_path / "_metadata" / "structured" / "validation_summary.json"
    before = summary.read_bytes()

    def fail_write(*args, **kwargs):
        raise OSError("simulated local write failure")

    monkeypatch.setattr(StructuredCorpusBuilder, "_write", fail_write)
    with pytest.raises(OSError):
        StructuredCorpusBuilder().build(tmp_path, tmp_path / "inventory.csv")
    assert summary.read_bytes() == before
    assert not list((tmp_path / "_metadata").glob(".structured_build_*"))


def test_query_service_and_safe_local_resolution(tmp_path: Path) -> None:
    rows = [
        _row("qp", "corpus/CPA/2024/December/CPA Paper 12.pdf", category="question_papers"),
        _row("solution", "corpus/CPA/2024/December/CPA Paper 12 solution.pdf", category="solutions"),
    ]
    source_hashes = {row["relative_path"]: hashlib.sha256(b"%PDF-test").hexdigest() for row in rows}
    _build(tmp_path, rows)
    service = QuestionBankService(tmp_path)
    exam = service.list_papers(year=2024, query="Advanced Financial")
    assert len(exam) == 1
    logical_id = exam[0]["logical_exam_id"]
    assert service.list_years() == [2024]
    assert service.list_sittings(2024) == ["December"]
    assert len(service.get_question_papers(logical_id)) == 1
    assert len(service.get_solutions(logical_id)) == 1
    document = service.get_question_papers(logical_id)[0]
    assert service.resolve_local_file(document["document_id"]).is_file()
    document["physical_path"] = "../outside.pdf"
    with pytest.raises(ValueError):
        service.resolve_local_file(document["document_id"])
    assert {path: hashlib.sha256((tmp_path / path).read_bytes()).hexdigest() for path in source_hashes} == source_hashes


def test_sitting_wide_report_relates_to_each_exam_in_cohort(tmp_path: Path) -> None:
    rows = [
        _row("qp", "corpus/CPA/2020/December/CPA Paper 1.pdf", category="question_papers"),
        _row("report", "corpus/CPA/2020/December/CPA Examiners Report.pdf", category="comments"),
    ]
    _build(tmp_path, rows)
    report = next(row for row in _csv(tmp_path, "documents.csv") if row["document_type"] == "SITTING_WIDE")
    relationships = [row for row in _csv(tmp_path, "relationships.csv") if row["source_document_id"] == report["document_id"]]
    assert [row["relationship_type"] for row in relationships] == ["SITTING_WIDE_COMPANION_OF"]


def test_historical_gold_authorities_reconcile_when_available() -> None:
    sibling = Path(__file__).resolve().parents[2] / "ICPAU_RAG_Prep"
    if not (sibling / "authority" / "cpa_rag_asset_selection_authority.json").is_file():
        pytest.skip("Read-only historical authority workspace is unavailable.")
    result = run_historical_regression(sibling)
    assert (result["physical_qps"], result["logical_qps"], result["physical_solutions"]) == (1225, 1059, 982)
    assert (result["structured_documents"], result["preferred_component_assets"], result["exact_duplicate_assets"]) == (2698, 2157, 531)
    assert result["unresolved_relationships"] == {
        "INSUFFICIENT_IDENTITY": 0, "AMBIGUOUS_MULTIPLE_QPS": 0, "QP_ANCHOR_MISSING": 0,
    }
    assert result["curriculum_2012_2026_complete"] is True
    assert result["named_cases"] == {
        "2021_DEC_P18_MULTIPART": ["AFTERNOON_QUESTIONS", "MORNING_MATERIAL"],
        "2017_P18_FILENAME_OVERRIDE": True,
        "2021_DEC_P18_SOLUTION_COMPLETE_VS_PARTIAL": ["PARTIAL_COPY_OF", "PREFERRED_SOLUTION"],
        "2022_JUNE_P8_PREFERRED_VS_ALTERNATE": ["ALTERNATE_COPY_OF", "PREFERRED_SOLUTION"],
        "2024_DEC_P12_PREFERRED_VS_ALTERNATE": ["ALTERNATE_COPY_OF", "PREFERRED_SOLUTION"],
        "2015_JUNE_P5_PREFERRED_VS_PARTIAL": ["EXACT_DUPLICATE_OF", "PARTIAL_COPY_OF", "PREFERRED_SOLUTION"],
        "ADJACENT_MONTH_CANONICAL_SITTING": True,
    }
