"""Read-only query service for structured-corpus portable exports."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any


class QuestionBankService:
    def __init__(self, collection_root: Path) -> None:
        self.collection_root = Path(collection_root).resolve()
        self.structured = self.collection_root / "_metadata" / "structured"
        self.documents = self._csv("documents.csv")
        self.logical_exams = self._csv("logical_exams.csv")
        self.relationships = self._csv("relationships.csv")
        self.review_items = self._csv("review_queue.csv")
        summary = self.structured / "validation_summary.json"
        self.summary = json.loads(summary.read_text(encoding="utf-8")) if summary.is_file() else {"status": "NOT_BUILT"}

    def _csv(self, name: str) -> list[dict[str, str]]:
        path = self.structured / name
        if not path.is_file():
            return []
        with path.open(encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))

    def list_years(self) -> list[int]:
        return sorted({int(row["year"]) for row in self.logical_exams if row["year"]})

    def list_sittings(self, year: int | None = None) -> list[str]:
        return sorted({row["canonical_sitting"] for row in self.logical_exams if row["canonical_sitting"] and (year is None or row["year"] == str(year))})

    def list_levels(self) -> list[str]:
        return sorted({row["level"] for row in self.logical_exams if row["level"]})

    def list_papers(self, *, year: int | None = None, query: str = "") -> list[dict[str, str]]:
        needle = query.casefold()
        return [row for row in self.logical_exams if (year is None or row["year"] == str(year)) and (
            not needle or needle in row["paper_name"].casefold() or needle == row["paper_number"].casefold()
        )]

    def find_logical_exam(self, logical_exam_id: str) -> dict[str, str] | None:
        return next((row for row in self.logical_exams if row["logical_exam_id"] == logical_exam_id), None)

    def search_exams(
        self,
        *,
        year: str = "",
        sitting: str = "",
        level: str = "",
        paper_number: str = "",
        paper_name: str = "",
        has_qp: bool = False,
        has_solution: bool = False,
        has_comment: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> dict[str, Any]:
        page = max(1, page)
        page_size = min(100, max(1, page_size))
        availability: dict[str, set[str]] = {}
        physical_sittings: dict[str, set[str]] = {}
        for document in self.documents:
            logical_id = document["logical_exam_id"]
            if not logical_id:
                continue
            if document["asset_status"] in {"PREFERRED", "PREFERRED_COMPONENT"}:
                availability.setdefault(logical_id, set()).add(document["document_type"])
            if document["physical_sitting"]:
                physical_sittings.setdefault(logical_id, set()).add(document["physical_sitting"])
        needle = paper_name.casefold().strip()
        matches = []
        for exam in self.logical_exams:
            available = availability.get(exam["logical_exam_id"], set())
            if year and exam["year"] != year:
                continue
            if sitting and exam["canonical_sitting"] != sitting:
                continue
            if level and exam["level"] != level:
                continue
            if paper_number and exam["paper_number"] != paper_number:
                continue
            if needle and needle not in exam["paper_name"].casefold():
                continue
            if has_qp and "QUESTION_PAPER" not in available:
                continue
            if has_solution and "SOLUTION" not in available:
                continue
            if has_comment and "COMMENT" not in available:
                continue
            matches.append({
                **exam,
                "has_qp": "QUESTION_PAPER" in available,
                "has_solution": "SOLUTION" in available,
                "has_comment": "COMMENT" in available,
                "physical_sittings": sorted(physical_sittings.get(exam["logical_exam_id"], set())),
            })
        matches.sort(key=lambda row: (-int(row["year"] or 0), row["canonical_sitting"], int(row["paper_number"] or 0), row["paper_name"]))
        total = len(matches)
        pages = max(1, math.ceil(total / page_size))
        page = min(page, pages)
        start = (page - 1) * page_size
        return {"items": matches[start:start + page_size], "total": total, "page": page, "page_size": page_size, "pages": pages}

    def assets(self, logical_exam_id: str, document_type: str | None = None, *, preferred_only: bool = True) -> list[dict[str, str]]:
        preferred = {"PREFERRED", "PREFERRED_COMPONENT"}
        related_ids = {
            row["source_document_id"] for row in self.relationships
            if row["logical_exam_id"] == logical_exam_id
        }
        return [row for row in self.documents if (row["logical_exam_id"] == logical_exam_id or row["document_id"] in related_ids) and (
            document_type is None or row["document_type"] == document_type
        ) and (not preferred_only or row["asset_status"] in preferred)]

    def get_question_papers(self, logical_exam_id: str) -> list[dict[str, str]]:
        return self.assets(logical_exam_id, "QUESTION_PAPER")

    def get_solutions(self, logical_exam_id: str) -> list[dict[str, str]]:
        return self.assets(logical_exam_id, "SOLUTION")

    def get_comments(self, logical_exam_id: str) -> list[dict[str, str]]:
        return self.assets(logical_exam_id, "COMMENT")

    def get_related_assets(self, logical_exam_id: str) -> list[dict[str, str]]:
        return self.assets(logical_exam_id, preferred_only=False)

    def get_provenance(self, document_id: str) -> dict[str, Any] | None:
        row = next((item for item in self.documents if item["document_id"] == document_id), None)
        if row is None:
            return None
        return {**row, "relationships": [item for item in self.relationships if item["source_document_id"] == document_id]}

    def resolve_local_file(self, document_id: str) -> Path:
        row = next((item for item in self.documents if item["document_id"] == document_id), None)
        if row is None:
            raise FileNotFoundError("Structured document was not found.")
        relative = Path(row["physical_path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Structured document path is unsafe.")
        target = (self.collection_root / relative).resolve()
        try:
            target.relative_to(self.collection_root)
        except ValueError as exc:
            raise ValueError("Structured document path leaves the collection root.") from exc
        if not target.is_file():
            raise FileNotFoundError("Structured document file is unavailable.")
        return target
