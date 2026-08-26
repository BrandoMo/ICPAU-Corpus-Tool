import csv

import pytest

from icpau_corpus.archive_policy import (
    ArchiveAssessment,
    ArchiveScopeClassification,
    assess_archive,
    load_archive_evidence,
)
from icpau_corpus.paths import DEFAULT_ARCHIVE_EVIDENCE_FILE
from icpau_corpus.catalogue import Catalogue, CatalogueRecord
from icpau_corpus.planner import build_collection_plan


@pytest.mark.parametrize(
    ("assessment", "classification", "decision"),
    [
        (ArchiveAssessment(4, 0, 4, 0, 0, 0), ArchiveScopeClassification.NON_TARGET_ARCHIVE, "EXCLUDE"),
        (ArchiveAssessment(4, 4, 0, 0, 4, 0), ArchiveScopeClassification.REDUNDANT_TARGET_ARCHIVE, "EXCLUDE"),
        (ArchiveAssessment(4, 4, 0, 0, 3, 1), ArchiveScopeClassification.REQUIRED_TARGET_ARCHIVE, "INCLUDE"),
        (ArchiveAssessment(4, 2, 2, 0, 2, 0), ArchiveScopeClassification.MIXED_ARCHIVE_TARGET_MEMBERS_AVAILABLE_DIRECTLY, "EXCLUDE"),
        (ArchiveAssessment(4, 2, 2, 0, 1, 1), ArchiveScopeClassification.MIXED_ARCHIVE_TARGET_MEMBERS_NOT_FULLY_AVAILABLE, "INCLUDE"),
        (ArchiveAssessment(4, 2, 1, 1, 1, 1), ArchiveScopeClassification.UNKNOWN_ARCHIVE, "REVIEW"),
        (ArchiveAssessment(0, 0, 0, 0, 0, 0), ArchiveScopeClassification.UNKNOWN_ARCHIVE, "REVIEW"),
    ],
)
def test_general_archive_necessity_model(assessment, classification, decision) -> None:
    result = assess_archive(assessment)
    assert result.classification is classification
    assert result.decision == decision


def test_case_variant_solution_references_share_physical_archive_evidence() -> None:
    evidence = load_archive_evidence(DEFAULT_ARCHIVE_EVIDENCE_FILE)
    first = evidence["rec_07ad4e70aa85495ab511"]
    second = evidence["rec_000bd47e9fc7839a95fb"]
    assert first.archive_portal_path != second.archive_portal_path
    assert first.archive_sha256_if_local == second.archive_sha256_if_local
    assert first.assessment == second.assessment

    records = tuple(
        CatalogueRecord(
            record_id=item.catalogue_record_id,
            source_url=f"https://icpauportal.com/{item.archive_portal_path}",
            portal_path=item.archive_portal_path,
            filename="Solutions.zip",
            extension=".zip",
            directory_hierarchy=("Students", item.archive_portal_path.split("/")[1]),
            source_metadata={},
        )
        for item in (first, second)
    )
    plan = build_collection_plan(Catalogue(DEFAULT_ARCHIVE_EVIDENCE_FILE, "fixture", records))
    assert [item.is_duplicate_archive_content_reference for item in plan.records] == [False, True]
    assert plan.summary()["duplicate_archive_content_references"] == 1
    assert plan.summary()["estimated_distinct_source_downloads"] == 1


def test_archive_report_has_required_deterministic_fields() -> None:
    with DEFAULT_ARCHIVE_EVIDENCE_FILE.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 3
    assert set(rows[0]) == {
        "catalogue_record_id", "archive_portal_path", "archive_sha256_if_local", "member_count",
        "recognized_cpa_members", "recognized_non_cpa_members", "unknown_members",
        "cpa_members_with_direct_catalogue_url", "cpa_members_without_direct_catalogue_url",
        "archive_scope_classification", "planner_decision", "reason_code", "evidence",
    }
