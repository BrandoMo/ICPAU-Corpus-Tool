"""Declarative, offline acquisition-scope classification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .archive_policy import load_archive_evidence
from .catalogue import CatalogueRecord
from .config import load_acquisition_scope
from .image_evidence import RULE_ID as NON_DOCUMENT_IMAGE_RULE_ID
from .image_evidence import load_non_document_image_evidence
from .paths import DEFAULT_ARCHIVE_EVIDENCE_FILE, DEFAULT_NON_DOCUMENT_IMAGE_EVIDENCE_FILE


class ScopeDecisionValue(StrEnum):
    INCLUDE = "INCLUDE"
    EXCLUDE = "EXCLUDE"
    REVIEW = "REVIEW"


@dataclass(frozen=True, slots=True)
class ScopeDecision:
    decision: ScopeDecisionValue
    reason_code: str
    qualification: str = ""
    material_category: str = ""
    archive_scope_classification: str = ""
    archive_sha256_if_local: str = ""
    matched_rule_id: str = ""
    explanation: str = ""


def _label(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


class ScopeClassifier:
    def __init__(
        self,
        policy: dict[str, Any] | None = None,
        archive_evidence: dict[str, Any] | None = None,
        non_document_image_evidence: dict[str, Any] | None = None,
    ) -> None:
        self.policy = policy or load_acquisition_scope()
        qualification = self.policy["qualification"]
        self.include_labels = {
            _label(alias): name
            for name, aliases in qualification["include_labels"].items()
            for alias in aliases
        }
        self.exclude_labels = {
            _label(alias): name
            for name, aliases in qualification["exclude_labels"].items()
            for alias in aliases
        }
        categories = self.policy["categories"]
        self.include_categories = {
            _label(branch): (category, details["rule_id"])
            for category, details in categories["include"].items()
            for branch in details["branch_labels"]
        }
        self.exclude_categories = {
            _label(branch): (category, details["rule_id"])
            for category, details in categories["exclude"].items()
            for branch in details["branch_labels"]
        }
        self.review_reason = self.policy["unknown"]["reason_code"]
        filename_rules = self.policy["filename_qualification"]
        aliases = {**self.include_labels, **self.exclude_labels}
        labels = sorted(aliases, key=len, reverse=True)
        separator = filename_rules["separator_pattern"]
        self.filename_qualification = re.compile(
            rf"^(?P<label>{'|'.join(re.escape(label) for label in labels)})(?=$|{separator})",
            re.IGNORECASE,
        )
        self.filename_aliases = aliases
        self.filename_rule_ids = filename_rules["rule_ids"]
        self.archive_evidence = archive_evidence if archive_evidence is not None else load_archive_evidence(DEFAULT_ARCHIVE_EVIDENCE_FILE)
        self.non_document_image_evidence = (
            non_document_image_evidence
            if non_document_image_evidence is not None
            else load_non_document_image_evidence(DEFAULT_NON_DOCUMENT_IMAGE_EVIDENCE_FILE)
        )

    def qualification_from_member_path(self, member_path: str, *, inherited: str = "") -> str:
        """Apply the same exact/anchored qualification evidence to an archive member path."""
        components = [component for component in re.split(r"[/\\]+", member_path) if component]
        qualification = ""
        for component in components[:-1]:
            normalized = _label(component)
            if normalized in self.include_labels:
                qualification = self.include_labels[normalized]
                continue
            if normalized in self.exclude_labels:
                qualification = self.exclude_labels[normalized]
        if qualification:
            return qualification
        if components:
            normalized = _label(components[-1])
            if normalized in self.include_labels:
                return self.include_labels[normalized]
            if normalized in self.exclude_labels:
                return self.exclude_labels[normalized]
            match = self.filename_qualification.match(components[-1].strip())
            if match:
                return self.filename_aliases[_label(match.group("label"))]
        return inherited

    def classify(self, record: CatalogueRecord) -> ScopeDecision:
        hierarchy = tuple(_label(component) for component in record.directory_hierarchy)
        branch = hierarchy[1] if len(hierarchy) >= 2 and hierarchy[0] == "students" else ""

        excluded_category = self.exclude_categories.get(branch)
        if excluded_category:
            category, rule_id = excluded_category
            return ScopeDecision(
                ScopeDecisionValue.EXCLUDE,
                reason_code=rule_id,
                material_category=category,
                matched_rule_id=rule_id,
                explanation="The catalogue branch is an evidence-backed heavy or non-target category.",
            )

        excluded_qualification = next(
            (self.exclude_labels[component] for component in hierarchy if component in self.exclude_labels),
            "",
        )
        if excluded_qualification:
            rule_id = f"EXCLUDE_QUALIFICATION_{excluded_qualification}"
            return ScopeDecision(
                ScopeDecisionValue.EXCLUDE,
                reason_code=rule_id,
                qualification=excluded_qualification,
                matched_rule_id=rule_id,
                explanation=f"The catalogue hierarchy explicitly identifies {excluded_qualification} material.",
            )

        qualification = next(
            (self.include_labels[component] for component in hierarchy if component in self.include_labels),
            "",
        )
        included_category = self.include_categories.get(branch)
        filename_match = None
        if not qualification:
            filename_match = self.filename_qualification.match(record.filename.strip())
            if filename_match:
                qualification = self.filename_aliases[_label(filename_match.group("label"))]
                rule_id = self.filename_rule_ids[qualification]
                if qualification != "CPA":
                    return ScopeDecision(
                        ScopeDecisionValue.EXCLUDE,
                        reason_code=rule_id,
                        qualification=qualification,
                        material_category=included_category[0] if included_category else "",
                        matched_rule_id=rule_id,
                        explanation="A generic hierarchy is resolved by an exact qualification label anchored at the filename start.",
                    )
        if qualification == "CPA" and included_category:
            category, rule_id = included_category
            matched_rule_id = self.filename_rule_ids["CPA"] if filename_match else rule_id
            return ScopeDecision(
                ScopeDecisionValue.INCLUDE,
                reason_code=matched_rule_id,
                qualification="CPA",
                material_category=category,
                matched_rule_id=matched_rule_id,
                explanation=(
                    "A generic hierarchy is resolved by an exact CPA label anchored at the filename start."
                    if filename_match else
                    "The catalogue hierarchy explicitly identifies CPA material in an included branch."
                ),
            )

        archive = self.archive_evidence.get(record.record_id)
        if archive:
            result = archive.result
            return ScopeDecision(
                ScopeDecisionValue(result.decision),
                reason_code=result.reason_code,
                material_category=included_category[0] if included_category else "",
                archive_scope_classification=result.classification.value,
                archive_sha256_if_local=archive.archive_sha256_if_local,
                matched_rule_id=result.reason_code,
                explanation=archive.evidence,
            )

        image = self.non_document_image_evidence.get(record.record_id)
        if image:
            return ScopeDecision(
                ScopeDecisionValue.EXCLUDE,
                reason_code=NON_DOCUMENT_IMAGE_RULE_ID,
                material_category=included_category[0] if included_category else "",
                matched_rule_id=NON_DOCUMENT_IMAGE_RULE_ID,
                explanation=image.evidence,
            )

        category = included_category[0] if included_category else ""
        return ScopeDecision(
            ScopeDecisionValue.REVIEW,
            reason_code=self.review_reason,
            qualification=qualification,
            material_category=category,
            matched_rule_id="UNKNOWN_SCOPE_REVIEW",
            explanation="Catalogue evidence is insufficient for deterministic inclusion or exclusion.",
        )
