"""Read-only regression adapter for the final historical authority exports.

This module is not used by production runtime. It proves that the portable
structured concepts still reconcile with the closed historical authority.
"""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_historical_regression(authority_root: Path) -> dict[str, Any]:
    """Validate and summarize actual authority rows without modifying either workspace."""
    root = Path(authority_root).resolve()
    logical_authority_path = root / "authority" / "cpa_qp_logical_authority.json"
    asset_authority_path = root / "authority" / "cpa_rag_asset_selection_authority.json"
    logical_authority = json.loads(logical_authority_path.read_text(encoding="utf-8-sig"))
    asset_authority = json.loads(asset_authority_path.read_text(encoding="utf-8-sig"))
    logical_path = root / logical_authority["logical_index"]
    asset_path = root / asset_authority["ledger"]
    if _sha256(logical_path) != logical_authority["logical_index_sha256"]:
        raise ValueError("Historical logical authority hash mismatch.")
    if _sha256(asset_path) != asset_authority["ledger_sha256"]:
        raise ValueError("Historical asset authority hash mismatch.")
    logical = _rows(logical_path)
    assets = _rows(asset_path)
    review = _rows(root / "reports" / "cpa_companion_relationship_review_current.csv")
    missing = _rows(root / "reports" / "cpa_curriculum_missing_qps_current.csv")
    qps = [row for row in assets if row["role"] == "QP"]
    solutions = [row for row in assets if row["role"] == "SOLUTION"]
    comments = [row for row in assets if row["role"] == "COMMENT"]
    logical_ids = {row["logical_qp_id"] for row in logical}
    role_types = {
        "QP": "QUESTION_PAPER", "SOLUTION": "SOLUTION", "COMMENT": "COMMENT",
        "SITTING_REPORT": "SITTING_WIDE", "COMMENT_REPORT": "SITTING_WIDE",
    }
    status_types = {
        "PREFERRED_SOLUTION": "PREFERRED", "PREFERRED_COMMENT": "PREFERRED",
        "PREFERRED_SITTING_WIDE": "PREFERRED", "EXACT_DUPLICATE_OF": "EXACT_DUPLICATE",
        "PARTIAL_COPY_OF": "PARTIAL_COPY", "ALTERNATE_COPY_OF": "ALTERNATE_COPY",
    }
    normalized_assets = []
    relationships = []
    for row in assets:
        document_type = role_types.get(row["role"], "QUESTION_PAPER" if row["role"] == "QP" else row["role"])
        selection_status = status_types.get(row["selection_status"], row["selection_status"])
        portable = {
            "inventory_id": row["inventory_id"], "document_type": document_type,
            "logical_exam_id": row["logical_qp_id"], "year": row["year"], "canonical_sitting": row["sitting"],
            "paper_number": row["paper_number"], "paper_name": row["paper_name"], "source_filename": row["filename"],
            "sha256": row["sha256"], "component_type": row["subtype"] or "MAIN_PAPER",
            "asset_status": status_types.get(selection_status, selection_status),
            "preferred_inventory_id": row["preferred_inventory_id"],
        }
        normalized_assets.append(portable)
        if row["logical_qp_id"]:
            if row["logical_qp_id"] not in logical_ids:
                raise ValueError("Historical asset points to an unknown logical exam.")
            relationships.append((row["inventory_id"], row["logical_qp_id"], "COMPONENT_OF" if row["role"] == "QP" else "COMPANION_OF"))
    portable_sha256 = hashlib.sha256(
        json.dumps(sorted(normalized_assets, key=lambda row: row["inventory_id"]), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    status_counts = Counter(row["asset_status"] for row in normalized_assets)
    unresolved = {
        "INSUFFICIENT_IDENTITY": sum(row.get("relationship_status") == "INSUFFICIENT_IDENTITY" for row in review),
        "AMBIGUOUS_MULTIPLE_QPS": sum(row.get("relationship_status") == "AMBIGUOUS_MULTIPLE_QPS" for row in review),
        "QP_ANCHOR_MISSING": sum(row.get("relationship_status") == "QP_ANCHOR_MISSING" for row in review),
    }

    def matching(rows: list[dict[str, str]], year: str, sitting: str, paper: str) -> list[dict[str, str]]:
        return [row for row in rows if row["year"] == year and row["sitting"] == sitting and row["paper_number"] == paper]

    p18_2021_qp = matching(qps, "2021", "December", "18")
    p18_2021_solution = matching(solutions, "2021", "December", "18")
    p18_2017 = matching(qps, "2017", "May", "18")
    p8_2022 = matching(solutions, "2022", "June", "8")
    p12_2024 = matching(solutions, "2024", "December", "12")
    p5_2015 = matching(solutions, "2015", "June", "5")
    named_cases = {
        "2021_DEC_P18_MULTIPART": sorted(row["subtype"] for row in p18_2021_qp if row["selection_status"] == "PREFERRED_COMPONENT"),
        "2017_P18_FILENAME_OVERRIDE": any("OVERRIDES_MISNAMED_SOURCE_FILENAME" in row["selection_reason"] for row in p18_2017),
        "2021_DEC_P18_SOLUTION_COMPLETE_VS_PARTIAL": sorted(row["selection_status"] for row in p18_2021_solution),
        "2022_JUNE_P8_PREFERRED_VS_ALTERNATE": sorted(row["selection_status"] for row in p8_2022),
        "2024_DEC_P12_PREFERRED_VS_ALTERNATE": sorted(row["selection_status"] for row in p12_2024),
        "2015_JUNE_P5_PREFERRED_VS_PARTIAL": sorted(set(row["selection_status"] for row in p5_2015)),
        "ADJACENT_MONTH_CANONICAL_SITTING": any(
            row["resolved_exam_year"] == "2017"
            and row["resolved_exam_sitting"] == "May"
            and "June" in row["document_sitting_values"]
            for row in logical
        ),
    }
    return {
        "logical_authority_sha256": _sha256(logical_path),
        "asset_authority_sha256": _sha256(asset_path),
        "physical_qps": len(qps),
        "logical_qps": len(logical),
        "physical_solutions": len(solutions),
        "comments": len(comments),
        "structured_documents": len(normalized_assets),
        "explicit_relationships": len(relationships),
        "portable_structured_sha256": portable_sha256,
        "preferred_component_assets": status_counts["PREFERRED"] + status_counts["PREFERRED_COMPONENT"],
        "exact_duplicate_assets": status_counts["EXACT_DUPLICATE"],
        "unresolved_relationships": unresolved,
        "curriculum_2012_2026_missing_qps": len(missing),
        "curriculum_2012_2026_complete": not missing,
        "named_cases": named_cases,
        "source_files_modified": 0,
    }
