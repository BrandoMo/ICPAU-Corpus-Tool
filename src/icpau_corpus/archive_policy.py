"""Archive relevance and download-necessity policy for offline planning."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class ArchiveScopeClassification(StrEnum):
    REQUIRED_TARGET_ARCHIVE = "REQUIRED_TARGET_ARCHIVE"
    REDUNDANT_TARGET_ARCHIVE = "REDUNDANT_TARGET_ARCHIVE"
    MIXED_ARCHIVE_TARGET_MEMBERS_AVAILABLE_DIRECTLY = "MIXED_ARCHIVE_TARGET_MEMBERS_AVAILABLE_DIRECTLY"
    MIXED_ARCHIVE_TARGET_MEMBERS_NOT_FULLY_AVAILABLE = "MIXED_ARCHIVE_TARGET_MEMBERS_NOT_FULLY_AVAILABLE"
    NON_TARGET_ARCHIVE = "NON_TARGET_ARCHIVE"
    UNKNOWN_ARCHIVE = "UNKNOWN_ARCHIVE"


@dataclass(frozen=True, slots=True)
class ArchiveAssessment:
    member_count: int
    recognized_cpa_members: int
    recognized_non_cpa_members: int
    unknown_members: int
    cpa_members_with_direct_catalogue_url: int
    cpa_members_without_direct_catalogue_url: int


@dataclass(frozen=True, slots=True)
class ArchivePolicyResult:
    classification: ArchiveScopeClassification
    decision: str
    reason_code: str


@dataclass(frozen=True, slots=True)
class ArchiveEvidence:
    catalogue_record_id: str
    archive_portal_path: str
    archive_sha256_if_local: str
    assessment: ArchiveAssessment
    result: ArchivePolicyResult
    evidence: str


def assess_archive(assessment: ArchiveAssessment) -> ArchivePolicyResult:
    """Separate archive relevance from whether the archive must be acquired."""
    cpa = assessment.recognized_cpa_members
    non_cpa = assessment.recognized_non_cpa_members
    unknown = assessment.unknown_members
    missing = assessment.cpa_members_without_direct_catalogue_url
    direct_total = (
        assessment.cpa_members_with_direct_catalogue_url
        + assessment.cpa_members_without_direct_catalogue_url
    )
    if assessment.member_count <= 0 or unknown or cpa + non_cpa != assessment.member_count or direct_total != cpa:
        classification = ArchiveScopeClassification.UNKNOWN_ARCHIVE
        return ArchivePolicyResult(classification, "REVIEW", "REVIEW_ARCHIVE_SCOPE")
    if not cpa:
        classification = ArchiveScopeClassification.NON_TARGET_ARCHIVE
        return ArchivePolicyResult(classification, "EXCLUDE", "EXCLUDE_NON_TARGET_ARCHIVE")
    if non_cpa and missing:
        classification = ArchiveScopeClassification.MIXED_ARCHIVE_TARGET_MEMBERS_NOT_FULLY_AVAILABLE
        return ArchivePolicyResult(classification, "INCLUDE", "INCLUDE_REQUIRED_MIXED_ARCHIVE")
    if non_cpa:
        classification = ArchiveScopeClassification.MIXED_ARCHIVE_TARGET_MEMBERS_AVAILABLE_DIRECTLY
        return ArchivePolicyResult(classification, "EXCLUDE", "EXCLUDE_MIXED_ARCHIVE_TARGET_MEMBERS_AVAILABLE_DIRECTLY")
    if missing:
        classification = ArchiveScopeClassification.REQUIRED_TARGET_ARCHIVE
        return ArchivePolicyResult(classification, "INCLUDE", "INCLUDE_REQUIRED_TARGET_ARCHIVE")
    classification = ArchiveScopeClassification.REDUNDANT_TARGET_ARCHIVE
    return ArchivePolicyResult(classification, "EXCLUDE", "EXCLUDE_REDUNDANT_TARGET_ARCHIVE")


def load_archive_evidence(path: Path) -> dict[str, ArchiveEvidence]:
    """Load small checked-in evidence metadata; never read or extract corpus content."""
    if not path.is_file():
        return {}
    evidence_by_record: dict[str, ArchiveEvidence] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            assessment = ArchiveAssessment(
                member_count=int(row["member_count"]),
                recognized_cpa_members=int(row["recognized_cpa_members"]),
                recognized_non_cpa_members=int(row["recognized_non_cpa_members"]),
                unknown_members=int(row["unknown_members"]),
                cpa_members_with_direct_catalogue_url=int(row["cpa_members_with_direct_catalogue_url"]),
                cpa_members_without_direct_catalogue_url=int(row["cpa_members_without_direct_catalogue_url"]),
            )
            result = assess_archive(assessment)
            if result.classification.value != row["archive_scope_classification"]:
                raise ValueError(f"Archive evidence classification mismatch for {row['catalogue_record_id']}")
            if result.decision != row["planner_decision"] or result.reason_code != row["reason_code"]:
                raise ValueError(f"Archive evidence planner outcome mismatch for {row['catalogue_record_id']}")
            evidence_by_record[row["catalogue_record_id"]] = ArchiveEvidence(
                catalogue_record_id=row["catalogue_record_id"],
                archive_portal_path=row["archive_portal_path"],
                archive_sha256_if_local=row["archive_sha256_if_local"],
                assessment=assessment,
                result=result,
                evidence=row["evidence"],
            )
    return evidence_by_record
