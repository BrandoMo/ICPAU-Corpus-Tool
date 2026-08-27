"""Read and validate the small, declarative acquisition scope."""

from pathlib import Path
from typing import Any

import yaml

from .paths import DEFAULT_SCOPE_FILE


def load_acquisition_scope(path: Path | None = None) -> dict[str, Any]:
    """Load acquisition scope without adding undocumented filtering rules."""
    scope_path = path or DEFAULT_SCOPE_FILE
    with scope_path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)

    if not isinstance(data, dict):
        raise ValueError("Acquisition scope must be a YAML mapping.")
    qualification = data.get("qualification")
    if not isinstance(qualification, dict) or qualification.get("include") != ["CPA"]:
        raise ValueError("Acquisition scope must include CPA as its sole target qualification.")
    if qualification.get("exclude") != ["ATD", "ATC", "CTA"]:
        raise ValueError("Acquisition scope must explicitly exclude ATD, ATC, and CTA.")
    categories = data.get("categories")
    if not isinstance(categories, dict) or not isinstance(categories.get("include"), dict):
        raise ValueError("Acquisition scope must define included material categories.")
    filename = data.get("filename_qualification")
    if not isinstance(filename, dict) or filename.get("precedence") != "after_explicit_hierarchy":
        raise ValueError("Filename qualification must follow explicit hierarchy evidence.")
    if set(filename.get("rule_ids", {})) != {"CPA", "ATD", "ATC", "CTA"}:
        raise ValueError("Filename qualification must define the recognized qualification rule IDs.")
    archive = data.get("archive_necessity")
    if not isinstance(archive, dict) or archive.get("unknown") != "review":
        raise ValueError("Unknown archive necessity must require review.")
    image = data.get("non_document_image")
    if not isinstance(image, dict) or image.get("rule_id") != "EXCLUDE_NON_DOCUMENT_PORTAL_IMAGE":
        raise ValueError("Non-document image policy must define its evidence-backed rule ID.")
    if image.get("extension_alone_is_sufficient") is not False:
        raise ValueError("An image extension alone must not trigger exclusion.")
    execution = data.get("collection_execution")
    if not isinstance(execution, dict) or not isinstance(execution.get("max_attempts"), int):
        raise ValueError("Collection execution must define a finite maximum attempt count.")
    if execution["max_attempts"] < 1 or execution.get("auth_failure_action") != "pause_auth_required":
        raise ValueError("Collection execution retry/auth policy is invalid.")
    extraction = data.get("archive_extraction")
    if not isinstance(extraction, dict) or extraction.get("recursive_enabled") is not True:
        raise ValueError("Archive extraction must explicitly configure recursion.")
    if extraction.get("unknown_member_action") != "REVIEW":
        raise ValueError("Unknown archive members must require review.")
    if extraction.get("member_scope_behaviour") != "qualification_path_and_anchored_label":
        raise ValueError("Archive member scope must use qualification paths and anchored labels.")
    for key in ("maximum_nested_depth", "maximum_extracted_bytes", "maximum_member_count", "maximum_compression_ratio"):
        if not isinstance(extraction.get(key), int) or extraction[key] < 1:
            raise ValueError(f"Archive extraction {key} must be a positive integer.")
    unknown = data.get("unknown")
    if not isinstance(unknown, dict) or unknown.get("action") != "review":
        raise ValueError("Unknown acquisition scope must require review.")
    return data
