"""Checked-in determinations for images proven to be non-document artifacts."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path


RULE_ID = "EXCLUDE_NON_DOCUMENT_PORTAL_IMAGE"
DETERMINATION = "NON_DOCUMENT_PORTAL_IMAGE"


@dataclass(frozen=True, slots=True)
class NonDocumentImageEvidence:
    catalogue_record_id: str
    portal_path: str
    sha256_if_local: str
    size_bytes: int
    width: int
    height: int
    media_type: str
    evidence: str


def load_non_document_image_evidence(path: Path) -> dict[str, NonDocumentImageEvidence]:
    """Load explicit determinations; an image extension alone creates no evidence."""
    if not path.is_file():
        return {}
    result: dict[str, NonDocumentImageEvidence] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["determination"] != DETERMINATION or row["rule_id"] != RULE_ID:
                raise ValueError(f"Invalid non-document image evidence for {row['catalogue_record_id']}")
            if row["evidence_source"] != "local_metadata_and_human_visual_inspection":
                raise ValueError(f"Incomplete non-document image evidence for {row['catalogue_record_id']}")
            result[row["catalogue_record_id"]] = NonDocumentImageEvidence(
                catalogue_record_id=row["catalogue_record_id"],
                portal_path=row["portal_path"],
                sha256_if_local=row["sha256_if_local"],
                size_bytes=int(row["size_bytes"]),
                width=int(row["width"]),
                height=int(row["height"]),
                media_type=row["media_type"],
                evidence=row["evidence"],
            )
    return result
