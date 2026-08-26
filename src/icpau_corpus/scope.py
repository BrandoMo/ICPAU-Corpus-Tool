"""Declarative, offline acquisition-scope classification."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .catalogue import CatalogueRecord
from .config import load_acquisition_scope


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
    matched_rule_id: str = ""
    explanation: str = ""


def _label(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


class ScopeClassifier:
    def __init__(self, policy: dict[str, Any] | None = None) -> None:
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
        if qualification == "CPA" and included_category:
            category, rule_id = included_category
            return ScopeDecision(
                ScopeDecisionValue.INCLUDE,
                reason_code=rule_id,
                qualification="CPA",
                material_category=category,
                matched_rule_id=rule_id,
                explanation="The catalogue hierarchy explicitly identifies CPA material in an included branch.",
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

