"""Offline collection planning, duplicate accounting, and deterministic artifacts."""

from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .catalogue import Catalogue, CatalogueRecord
from .paths import validate_output_root
from .scope import ScopeClassifier, ScopeDecision, ScopeDecisionValue
from .url_encoding import UnsafeUrlError, normalize_url


PLAN_FIELDS = (
    "record_id",
    "source_url",
    "portal_path",
    "filename",
    "extension",
    "decision",
    "reason_code",
    "matched_rule_id",
    "qualification",
    "material_category",
    "archive_scope_classification",
    "archive_sha256_if_local",
    "is_duplicate_reference",
    "is_duplicate_archive_content_reference",
    "canonical_source_url_reference",
    "canonical_archive_content_reference",
    "size_bytes_if_known",
)


@dataclass(frozen=True, slots=True)
class PlannedRecord:
    record: CatalogueRecord
    scope: ScopeDecision
    is_duplicate_reference: bool
    canonical_source_url_reference: str
    is_duplicate_archive_content_reference: bool = False
    canonical_archive_content_reference: str = ""


@dataclass(frozen=True, slots=True)
class CollectionPlan:
    catalogue: Catalogue
    records: tuple[PlannedRecord, ...]

    @property
    def included(self) -> tuple[PlannedRecord, ...]:
        return tuple(item for item in self.records if item.scope.decision is ScopeDecisionValue.INCLUDE)

    @property
    def excluded(self) -> tuple[PlannedRecord, ...]:
        return tuple(item for item in self.records if item.scope.decision is ScopeDecisionValue.EXCLUDE)

    @property
    def review(self) -> tuple[PlannedRecord, ...]:
        return tuple(item for item in self.records if item.scope.decision is ScopeDecisionValue.REVIEW)

    @property
    def collection_ready(self) -> bool:
        """Execution may proceed only after every parsed record has a final decision."""
        return not self.review

    def summary(self) -> dict[str, Any]:
        unique_all = {item.canonical_source_url_reference for item in self.records}
        unique_included = {item.canonical_source_url_reference for item in self.included}
        distinct_downloads = {
            (f"sha256:{item.scope.archive_sha256_if_local}" if item.scope.archive_sha256_if_local else item.canonical_source_url_reference)
            for item in self.included
        }
        known_sizes: dict[str, int] = {}
        for item in self.records:
            size = item.record.size_bytes_if_known
            if size is not None:
                known_sizes.setdefault(item.canonical_source_url_reference, size)
        return {
            "source_catalogue_sha256": self.catalogue.source_sha256,
            "total_references": len(self.records),
            "unique_source_urls": len(unique_all),
            "duplicate_catalogue_references": sum(item.is_duplicate_reference for item in self.records),
            "duplicate_archive_content_references": sum(item.is_duplicate_archive_content_reference for item in self.records),
            "included_references": len(self.included),
            "excluded_references": len(self.excluded),
            "review_references": len(self.review),
            "collection_ready": self.collection_ready,
            "unique_download_urls": len(unique_included),
            "estimated_distinct_source_downloads": len(distinct_downloads),
            "included_by_qualification": _counts(item.scope.qualification for item in self.included),
            "included_by_category": _counts(item.scope.material_category for item in self.included),
            "excluded_by_reason": _counts(item.scope.reason_code for item in self.excluded),
            "review_by_reason": _counts(item.scope.reason_code for item in self.review),
            "archive_decisions": _counts(item.scope.archive_scope_classification for item in self.records),
            "extension_counts": _counts(item.record.extension or "<none>" for item in self.records),
            "records_with_known_size": len(known_sizes),
            "known_total_bytes": sum(known_sizes.values()),
        }


@dataclass(frozen=True, slots=True)
class PlanArtifacts:
    run_id: str
    run_directory: Path
    source_catalogue: Path
    collection_plan: Path
    exclusions: Path
    review_required: Path
    plan_summary: Path


def _counts(values: Any) -> dict[str, int]:
    return dict(sorted(Counter(value for value in values if value).items()))


def _canonical_url(record: CatalogueRecord) -> str:
    try:
        return normalize_url(record.source_url)
    except (UnsafeUrlError, ValueError):
        return record.source_url.strip()


def build_collection_plan(catalogue: Catalogue, classifier: ScopeClassifier | None = None) -> CollectionPlan:
    active_classifier = classifier or ScopeClassifier()
    canonical_record_ids: dict[str, str] = {}
    canonical_archive_ids: dict[str, str] = {}
    planned: list[PlannedRecord] = []
    for record in catalogue.records:
        key = _canonical_url(record)
        canonical_id = canonical_record_ids.setdefault(key, record.record_id)
        scope = active_classifier.classify(record)
        archive_sha = scope.archive_sha256_if_local
        canonical_archive_id = canonical_archive_ids.setdefault(archive_sha, record.record_id) if archive_sha else ""
        planned.append(
            PlannedRecord(
                record=record,
                scope=scope,
                is_duplicate_reference=canonical_id != record.record_id,
                canonical_source_url_reference=canonical_id,
                is_duplicate_archive_content_reference=bool(archive_sha and canonical_archive_id != record.record_id),
                canonical_archive_content_reference=canonical_archive_id,
            )
        )
    return CollectionPlan(catalogue=catalogue, records=tuple(planned))


def _row(item: PlannedRecord) -> dict[str, object]:
    return {
        "record_id": item.record.record_id,
        "source_url": item.record.source_url,
        "portal_path": item.record.portal_path,
        "filename": item.record.filename,
        "extension": item.record.extension,
        "decision": item.scope.decision.value,
        "reason_code": item.scope.reason_code,
        "matched_rule_id": item.scope.matched_rule_id,
        "qualification": item.scope.qualification,
        "material_category": item.scope.material_category,
        "archive_scope_classification": item.scope.archive_scope_classification,
        "archive_sha256_if_local": item.scope.archive_sha256_if_local,
        "is_duplicate_reference": str(item.is_duplicate_reference).lower(),
        "is_duplicate_archive_content_reference": str(item.is_duplicate_archive_content_reference).lower(),
        "canonical_source_url_reference": item.canonical_source_url_reference,
        "canonical_archive_content_reference": item.canonical_archive_content_reference,
        "size_bytes_if_known": "" if item.record.size_bytes_if_known is None else item.record.size_bytes_if_known,
    }


def _write_csv(path: Path, records: tuple[PlannedRecord, ...]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PLAN_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(_row(item) for item in records)


def _default_run_id() -> str:
    return "PLAN_" + datetime.now(UTC).strftime("%Y%m%d_%H%M%S_%f")


def write_plan_artifacts(
    plan: CollectionPlan,
    output_root: Path,
    *,
    run_id: str | None = None,
) -> PlanArtifacts:
    root = validate_output_root(output_root)
    selected_run_id = run_id or _default_run_id()
    if not selected_run_id or any(character not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-" for character in selected_run_id):
        raise ValueError("Run ID may contain only letters, numbers, underscore, and hyphen.")
    run_directory = root / "_metadata" / "runs" / selected_run_id
    run_directory.mkdir(parents=True, exist_ok=False)

    source_catalogue = run_directory / "source_catalogue.json"
    source_data = json.loads(plan.catalogue.source_path.read_text(encoding="utf-8-sig"))
    source_catalogue.write_text(
        json.dumps(source_data, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    collection_plan = run_directory / "collection_plan.csv"
    exclusions = run_directory / "exclusions.csv"
    review_required = run_directory / "review_required.csv"
    plan_summary = run_directory / "plan_summary.json"
    _write_csv(collection_plan, plan.records)
    _write_csv(exclusions, plan.excluded)
    _write_csv(review_required, plan.review)
    summary = {"run_id": selected_run_id, **plan.summary()}
    plan_summary.write_text(
        json.dumps(summary, ensure_ascii=True, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return PlanArtifacts(
        run_id=selected_run_id,
        run_directory=run_directory,
        source_catalogue=source_catalogue,
        collection_plan=collection_plan,
        exclusions=exclusions,
        review_required=review_required,
        plan_summary=plan_summary,
    )
