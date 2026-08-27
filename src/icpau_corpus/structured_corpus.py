"""Deterministic structured-corpus exports over the immutable physical inventory."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import shutil
import uuid
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import StrEnum
from importlib import resources
from pathlib import Path, PurePosixPath
from typing import Any, Iterable, Mapping

from .paths import validate_output_root


RULE_VERSION = "structured-corpus-1.0"
MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)

# These are explicit, evidence-backed cohorts, not a rule that all adjacent months merge.
CANONICAL_COHORTS = {
    (2011, "December"): ("November", "PRE2012_STAGGERED_ADJACENT_MONTH_EARLIER_MONTH_PREVAILS"),
    (2016, "December"): ("November", "STAGGERED_ADJACENT_MONTH_COHORT_EARLIER_MONTH_PREVAILS"),
    (2017, "June"): ("May", "STAGGERED_ADJACENT_MONTH_COHORT_EARLIER_MONTH_PREVAILS"),
    (2017, "December"): ("November", "STAGGERED_ADJACENT_MONTH_COHORT_EARLIER_MONTH_PREVAILS"),
    (2018, "June"): ("May", "STAGGERED_ADJACENT_MONTH_COHORT_EARLIER_MONTH_PREVAILS"),
    (2023, "June"): ("May", "STAGGERED_ADJACENT_MONTH_COHORT_EARLIER_MONTH_PREVAILS"),
    (2023, "December"): ("November", "STAGGERED_ADJACENT_MONTH_COHORT_EARLIER_MONTH_PREVAILS"),
}


class DocumentType(StrEnum):
    QUESTION_PAPER = "QUESTION_PAPER"
    SOLUTION = "SOLUTION"
    COMMENT = "COMMENT"
    MODEL_MATERIAL = "MODEL_MATERIAL"
    SITTING_WIDE = "SITTING_WIDE"
    OTHER_UNKNOWN = "OTHER_UNKNOWN"


class AssetStatus(StrEnum):
    PREFERRED = "PREFERRED"
    PREFERRED_COMPONENT = "PREFERRED_COMPONENT"
    EXACT_DUPLICATE = "EXACT_DUPLICATE"
    PARTIAL_COPY = "PARTIAL_COPY"
    ALTERNATE_COPY = "ALTERNATE_COPY"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


@dataclass(slots=True)
class PaperIdentity:
    syllabus: str
    level: str
    paper_number: int
    paper_name: str


@dataclass(slots=True)
class DocumentRecord:
    document_id: str
    inventory_id: str
    qualification: str
    year: str
    physical_sitting: str
    canonical_sitting: str
    sitting_resolution: str
    syllabus: str
    level: str
    paper_number: str
    paper_name: str
    document_type: str
    logical_exam_id: str
    component_type: str
    asset_status: str
    preferred_document_id: str
    source_filename: str
    physical_path: str
    sha256: str
    size_bytes: str
    origin: str
    source_url: str
    source_catalogue_record_id: str
    identity_source: str
    identity_reason: str


@dataclass(slots=True)
class IdentityEvidence:
    """Optional stronger evidence keyed by SHA-256 or inventory ID."""

    qualification: str = ""
    year: str = ""
    physical_sitting: str = ""
    canonical_sitting: str = ""
    syllabus: str = ""
    level: str = ""
    paper_number: str = ""
    paper_name: str = ""
    document_type: str = ""
    logical_exam_id: str = ""
    component_type: str = ""
    asset_status: str = ""
    preferred_document_id: str = ""
    identity_source: str = "AUTHORITY_EVIDENCE"
    identity_reason: str = "EXPLICIT_DOCUMENT_EVIDENCE"


class SyllabusRegistry:
    def __init__(self, data: Mapping[str, Any]) -> None:
        self.data = dict(data)
        self._editions = list(self.data["syllabus_editions"])
        self._papers = {
            (str(row["syllabus_edition"]), int(row["paper_number"])): row
            for row in self.data["paper_versions"]
        }
        self._levels = {
            (str(row["syllabus_edition"]), int(row["level_number"])): row
            for row in self.data["level_versions"]
        }

    @classmethod
    def default(cls) -> "SyllabusRegistry":
        resource = resources.files("icpau_corpus").joinpath("resources/structured/syllabus_paper_registry.json")
        return cls(json.loads(resource.read_text(encoding="utf-8-sig")))

    @classmethod
    def from_path(cls, path: Path) -> "SyllabusRegistry":
        return cls(json.loads(Path(path).read_text(encoding="utf-8-sig")))

    def resolve(self, year: int, paper_number: int) -> PaperIdentity | None:
        edition = next(
            (
                str(row["syllabus_edition"])
                for row in self._editions
                if int(row["working_year_from"]) <= year <= int(row["working_year_to"])
            ),
            None,
        )
        if edition is None:
            return None
        paper = self._papers.get((edition, paper_number))
        if paper is None:
            return None
        level_number = int(paper["level_number"])
        level = self._levels[(edition, level_number)]
        return PaperIdentity(
            syllabus=edition,
            level=str(level.get("normalized_level_code") or level_number),
            paper_number=paper_number,
            paper_name=str(paper["paper_name"]),
        )

    def sha256(self) -> str:
        payload = json.dumps(self.data, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(payload).hexdigest()


def normalize_sitting(year: int, physical_sitting: str) -> tuple[str, str]:
    canonical = CANONICAL_COHORTS.get((year, physical_sitting))
    if canonical:
        return canonical
    return physical_sitting, "PHYSICAL_SITTING_RETAINED"


def logical_exam_id(qualification: str, year: str, sitting: str, syllabus: str, paper_number: str) -> str:
    coordinate = "\x1f".join((qualification, year, sitting, syllabus, paper_number))
    return "LEX-" + hashlib.sha256(coordinate.encode()).hexdigest()[:16].upper()


def _document_type(row: Mapping[str, str], text: str) -> DocumentType:
    category = row.get("material_category", "").casefold()
    lowered = text.casefold()
    if category == "question_papers" or "past papers" in lowered:
        return DocumentType.QUESTION_PAPER
    if category == "solutions" or "solution" in lowered or "marking guide" in lowered:
        return DocumentType.SOLUTION
    if category == "comments" or "examiner" in lowered or "comment" in lowered or "report" in lowered:
        return DocumentType.COMMENT
    if category == "model_material" or "model paper" in lowered:
        return DocumentType.MODEL_MATERIAL
    return DocumentType.OTHER_UNKNOWN


def _component(text: str) -> str:
    lowered = text.casefold()
    rules = (
        ("morning", "MORNING_MATERIAL"), ("afternoon", "AFTERNOON_QUESTIONS"),
        ("case study", "CASE_STUDY"), ("advance material", "ADVANCE_MATERIAL"),
        ("practical", "COMPUTER_PRACTICAL"), ("part ii", "PART_II"),
        ("(ii)", "PART_II"), ("_ii_", "PART_II"), ("part i", "PART_I"),
        ("(i)", "PART_I"), ("_i_", "PART_I"),
    )
    return next((component for token, component in rules if token in lowered), "MAIN_PAPER")


def _extract_identity(row: Mapping[str, str], registry: SyllabusRegistry) -> tuple[dict[str, str], list[str]]:
    text = " ".join((row.get("relative_path", ""), row.get("file_name", "")))
    years = re.findall(r"(?<!\d)((?:19|20)\d{2})(?!\d)", text)
    year = years[-1] if years else ""
    sitting = next((month for month in MONTHS if re.search(rf"\b{month}\b", text, re.I)), "")
    number_match = re.search(r"(?:\bpaper\s*|\bcpa\s*|\bp)(\d{1,2})\b", text, re.I)
    paper_number = number_match.group(1) if number_match else ""
    qualification = row.get("qualification", "").upper() or ("CPA" if re.search(r"\bCPA\b", text, re.I) else "")
    document_type = _document_type(row, text).value
    if document_type == DocumentType.COMMENT.value and not paper_number and re.search(r"\b(report|comments?)\b", text, re.I):
        document_type = DocumentType.SITTING_WIDE.value
    reasons: list[str] = []
    paper: PaperIdentity | None = None
    if year and paper_number:
        paper = registry.resolve(int(year), int(paper_number))
    if not qualification:
        reasons.append("QUALIFICATION_UNRESOLVED")
    if not year:
        reasons.append("YEAR_UNRESOLVED")
    if not sitting and document_type not in {DocumentType.MODEL_MATERIAL.value}:
        reasons.append("SITTING_UNRESOLVED")
    if not paper_number and document_type not in {DocumentType.SITTING_WIDE.value, DocumentType.MODEL_MATERIAL.value}:
        reasons.append("PAPER_NUMBER_UNRESOLVED")
    if paper_number and year and paper is None:
        reasons.append("SYLLABUS_PAPER_UNRESOLVED")
    canonical, sitting_reason = normalize_sitting(int(year), sitting) if year and sitting else (sitting, "")
    return {
        "qualification": qualification,
        "year": year,
        "physical_sitting": sitting,
        "canonical_sitting": canonical,
        "sitting_resolution": sitting_reason,
        "syllabus": paper.syllabus if paper else "",
        "level": paper.level if paper else "",
        "paper_number": paper_number,
        "paper_name": paper.paper_name if paper else "",
        "document_type": document_type,
        "component_type": _component(text),
    }, reasons


def _csv_bytes(fieldnames: Iterable[str], rows: Iterable[Mapping[str, Any]]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=tuple(fieldnames), lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def _atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    temporary.write_bytes(data)
    os.replace(temporary, path)


class StructuredCorpusBuilder:
    def __init__(self, registry: SyllabusRegistry | None = None) -> None:
        self.registry = registry or SyllabusRegistry.default()

    def build(
        self,
        collection_root: Path,
        inventory_path: Path,
        *,
        evidence_by_sha256: Mapping[str, IdentityEvidence] | None = None,
        evidence_by_inventory_id: Mapping[str, IdentityEvidence] | None = None,
        generated_at: str | None = None,
        software_commit: str = "UNKNOWN",
    ) -> dict[str, Any]:
        root = validate_output_root(collection_root)
        inventory = Path(inventory_path).resolve()
        if not inventory.is_file():
            raise FileNotFoundError("The complete physical inventory was not found.")
        try:
            inventory.relative_to(root)
        except ValueError as exc:
            raise ValueError("The physical inventory must belong to the configured collection root.") from exc
        with inventory.open(encoding="utf-8-sig", newline="") as handle:
            source_rows = list(csv.DictReader(handle))
        evidence_sha = evidence_by_sha256 or {}
        evidence_id = evidence_by_inventory_id or {}
        documents: list[DocumentRecord] = []
        review: list[dict[str, str]] = []
        for row in sorted(source_rows, key=lambda item: (item.get("relative_path", "").casefold(), item.get("sha256", ""))):
            relative = PurePosixPath(row.get("relative_path", ""))
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("Inventory contains an unsafe relative path.")
            inferred, reasons = _extract_identity(row, self.registry)
            evidence = evidence_id.get(row.get("inventory_id", "")) or evidence_sha.get(row.get("sha256", ""))
            if evidence:
                for key, value in asdict(evidence).items():
                    if value and key in inferred:
                        inferred[key] = value
                identity_source = evidence.identity_source
                identity_reason = evidence.identity_reason
                reasons = [] if all((inferred["qualification"], inferred["year"], inferred["canonical_sitting"], inferred["paper_number"])) else reasons
            else:
                identity_source = "INVENTORY_PATH_AND_PACKAGED_REGISTRY"
                identity_reason = "DETERMINISTIC_PATH_IDENTITY"
            logical_id = evidence.logical_exam_id if evidence and evidence.logical_exam_id else ""
            if not logical_id and all((inferred["qualification"], inferred["year"], inferred["canonical_sitting"], inferred["paper_number"])):
                logical_id = logical_exam_id(
                    inferred["qualification"], inferred["year"], inferred["canonical_sitting"],
                    inferred["syllabus"], inferred["paper_number"],
                )
            document_id = "DOC-" + hashlib.sha256(
                f"{row.get('inventory_id', '')}\x1f{row.get('sha256', '')}\x1f{relative.as_posix()}".encode()
            ).hexdigest()[:20].upper()
            status = evidence.asset_status if evidence and evidence.asset_status else (
                AssetStatus.REVIEW_REQUIRED.value if reasons else AssetStatus.PREFERRED.value
            )
            record = DocumentRecord(
                document_id=document_id,
                inventory_id=row.get("inventory_id", ""),
                qualification=inferred["qualification"], year=inferred["year"],
                physical_sitting=inferred["physical_sitting"], canonical_sitting=inferred["canonical_sitting"],
                sitting_resolution=inferred["sitting_resolution"], syllabus=inferred["syllabus"],
                level=inferred["level"], paper_number=inferred["paper_number"], paper_name=inferred["paper_name"],
                document_type=inferred["document_type"], logical_exam_id=logical_id,
                component_type=inferred["component_type"], asset_status=status,
                preferred_document_id=evidence.preferred_document_id if evidence else "",
                source_filename=row.get("file_name", relative.name), physical_path=relative.as_posix(),
                sha256=row.get("sha256", ""), size_bytes=row.get("size_bytes", ""), origin=row.get("origin", ""),
                source_url=row.get("source_url", ""), source_catalogue_record_id=row.get("source_catalogue_record_id", ""),
                identity_source=identity_source, identity_reason=identity_reason,
            )
            documents.append(record)
            if reasons:
                review.append({
                    "document_id": document_id, "inventory_id": record.inventory_id,
                    "physical_path": record.physical_path, "current_evidence": identity_source,
                    "candidate_identity": "|".join((record.year, record.canonical_sitting, record.paper_number, record.paper_name)),
                    "reason_code": ";".join(sorted(set(reasons))),
                })
        self._select_assets(documents, evidence_sha, evidence_id)
        metadata = root / "_metadata"
        staging = metadata / f".structured_build_{uuid.uuid4().hex}"
        final = metadata / "structured"
        try:
            result = self._write(
                staging, inventory, documents, review,
                generated_at=generated_at or datetime.now(timezone.utc).isoformat(),
                software_commit=software_commit,
            )
            self._promote(staging, final)
        except Exception:
            if staging.is_dir():
                shutil.rmtree(staging)
            raise
        result["structured_directory"] = str(final)
        return result

    @staticmethod
    def _select_assets(
        documents: list[DocumentRecord],
        evidence_sha: Mapping[str, IdentityEvidence],
        evidence_id: Mapping[str, IdentityEvidence],
    ) -> None:
        groups: dict[tuple[str, str, str], list[DocumentRecord]] = defaultdict(list)
        for record in documents:
            groups[(record.logical_exam_id, record.document_type, record.component_type)].append(record)
        for records in groups.values():
            if not records or not records[0].logical_exam_id:
                continue
            multipart = len({record.component_type for record in documents if record.logical_exam_id == records[0].logical_exam_id and record.document_type == DocumentType.QUESTION_PAPER.value}) > 1
            by_hash: dict[str, list[DocumentRecord]] = defaultdict(list)
            for record in records:
                by_hash[record.sha256].append(record)
            for copies in by_hash.values():
                preferred = copies[0]
                explicit = evidence_id.get(preferred.inventory_id) or evidence_sha.get(preferred.sha256)
                if not explicit and preferred.asset_status != AssetStatus.REVIEW_REQUIRED.value:
                    preferred.asset_status = AssetStatus.PREFERRED_COMPONENT.value if multipart else AssetStatus.PREFERRED.value
                for duplicate in copies[1:]:
                    explicit_duplicate = evidence_id.get(duplicate.inventory_id)
                    if not explicit_duplicate:
                        duplicate.asset_status = AssetStatus.EXACT_DUPLICATE.value
                        duplicate.preferred_document_id = preferred.document_id

    def _write(
        self,
        structured: Path,
        inventory: Path,
        documents: list[DocumentRecord],
        review: list[dict[str, str]],
        *,
        generated_at: str,
        software_commit: str,
    ) -> dict[str, Any]:
        document_rows = [asdict(record) for record in documents]
        logical_groups: dict[str, list[DocumentRecord]] = defaultdict(list)
        for record in documents:
            if record.logical_exam_id:
                logical_groups[record.logical_exam_id].append(record)
        logical_rows = []
        relationship_rows = []
        for logical_id, members in sorted(logical_groups.items()):
            anchor = members[0]
            logical_rows.append({
                "logical_exam_id": logical_id, "qualification": anchor.qualification, "year": anchor.year,
                "canonical_sitting": anchor.canonical_sitting, "syllabus": anchor.syllabus, "level": anchor.level,
                "paper_number": anchor.paper_number, "paper_name": anchor.paper_name,
                "question_paper_components": sum(item.document_type == DocumentType.QUESTION_PAPER.value for item in members),
                "solution_assets": sum(item.document_type == DocumentType.SOLUTION.value for item in members),
                "comment_assets": sum(item.document_type == DocumentType.COMMENT.value for item in members),
            })
            for member in members:
                relationship_rows.append({
                    "relationship_id": "REL-" + hashlib.sha256(f"{member.document_id}|{logical_id}".encode()).hexdigest()[:20].upper(),
                    "source_document_id": member.document_id, "logical_exam_id": logical_id,
                    "relationship_type": "COMPONENT_OF" if member.document_type == DocumentType.QUESTION_PAPER.value else "COMPANION_OF",
                    "document_type": member.document_type, "evidence": member.identity_reason,
                })
        sitting_wide = [row for row in documents if row.document_type == DocumentType.SITTING_WIDE.value]
        for report in sitting_wide:
            for exam in logical_rows:
                if exam["qualification"] == report.qualification and exam["year"] == report.year and exam["canonical_sitting"] == report.canonical_sitting:
                    relationship_rows.append({
                        "relationship_id": "REL-" + hashlib.sha256(f"{report.document_id}|{exam['logical_exam_id']}".encode()).hexdigest()[:20].upper(),
                        "source_document_id": report.document_id, "logical_exam_id": exam["logical_exam_id"],
                        "relationship_type": "SITTING_WIDE_COMPANION_OF", "document_type": report.document_type,
                        "evidence": report.identity_reason,
                    })
        selection_rows = [{
            "document_id": row.document_id, "logical_exam_id": row.logical_exam_id,
            "document_type": row.document_type, "component_type": row.component_type,
            "asset_status": row.asset_status, "preferred_document_id": row.preferred_document_id,
            "sha256": row.sha256, "physical_path": row.physical_path,
        } for row in documents]
        exports = {
            "documents.csv": _csv_bytes(DocumentRecord.__dataclass_fields__, document_rows),
            "logical_exams.csv": _csv_bytes(
                ("logical_exam_id", "qualification", "year", "canonical_sitting", "syllabus", "level", "paper_number", "paper_name", "question_paper_components", "solution_assets", "comment_assets"), logical_rows,
            ),
            "relationships.csv": _csv_bytes(
                ("relationship_id", "source_document_id", "logical_exam_id", "relationship_type", "document_type", "evidence"), relationship_rows,
            ),
            "asset_selection.csv": _csv_bytes(
                ("document_id", "logical_exam_id", "document_type", "component_type", "asset_status", "preferred_document_id", "sha256", "physical_path"), selection_rows,
            ),
            "review_queue.csv": _csv_bytes(
                ("document_id", "inventory_id", "physical_path", "current_evidence", "candidate_identity", "reason_code"), review,
            ),
        }
        for name, payload in exports.items():
            _atomic(structured / name, payload)
        source_hash = hashlib.sha256(inventory.read_bytes()).hexdigest()
        portable_hash = hashlib.sha256(b"".join(exports[name] for name in sorted(exports))).hexdigest()
        status = "REVIEW_REQUIRED" if review else "READY"
        summary = {
            "status": status,
            "physical_documents": len(documents),
            "logical_exams": len(logical_rows),
            "question_papers": sum(row.document_type == DocumentType.QUESTION_PAPER.value for row in documents),
            "solutions": sum(row.document_type == DocumentType.SOLUTION.value for row in documents),
            "comments": sum(row.document_type == DocumentType.COMMENT.value for row in documents),
            "review_items": len(review),
            "asset_status_counts": dict(sorted(Counter(row.asset_status for row in documents).items())),
        }
        metadata = {
            "schema_version": "1.0", "rule_version": RULE_VERSION,
            "source_inventory_sha256": source_hash, "registry_sha256": self.registry.sha256(),
            "portable_exports_sha256": portable_hash, "generated_at": generated_at,
            "software_commit": software_commit, "paths_are_collection_relative": True,
            "source_files_modified": 0,
        }
        _atomic(structured / "validation_summary.json", (json.dumps(summary, indent=2, sort_keys=True) + "\n").encode())
        _atomic(structured / "build_metadata.json", (json.dumps(metadata, indent=2, sort_keys=True) + "\n").encode())
        return {**summary, **metadata, "structured_directory": str(structured)}

    @staticmethod
    def _promote(staging: Path, final: Path) -> None:
        """Atomically promote complete derived metadata, retaining valid old state on failure."""
        backup = final.parent / f".structured_previous_{uuid.uuid4().hex}"
        had_previous = final.is_dir()
        if had_previous:
            os.replace(final, backup)
        try:
            os.replace(staging, final)
        except Exception:
            if had_previous and backup.is_dir() and not final.exists():
                os.replace(backup, final)
            raise
        if backup.is_dir():
            shutil.rmtree(backup)


def load_identity_evidence(path: Path) -> tuple[dict[str, IdentityEvidence], dict[str, IdentityEvidence]]:
    """Load a portable optional override ledger without machine-specific paths."""
    by_sha: dict[str, IdentityEvidence] = {}
    by_id: dict[str, IdentityEvidence] = {}
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            evidence = IdentityEvidence(**{key: row.get(key, "") for key in IdentityEvidence.__dataclass_fields__})
            if row.get("sha256"):
                by_sha[row["sha256"]] = evidence
            if row.get("inventory_id"):
                by_id[row["inventory_id"]] = evidence
    return by_sha, by_id


def build_structured_for_run(
    run_directory: Path,
    *,
    evidence_path: Path | None = None,
    software_commit: str = "UNKNOWN",
) -> dict[str, Any]:
    """Build from one completed run without duplicating its physical inventory."""
    directory = Path(run_directory).resolve()
    if len(directory.parents) < 3:
        raise ValueError("Run directory does not use the collection output contract.")
    collection_root = directory.parents[2]
    inventory = directory / "complete_file_inventory.csv"
    by_sha: dict[str, IdentityEvidence] = {}
    by_id: dict[str, IdentityEvidence] = {}
    if evidence_path is not None:
        by_sha, by_id = load_identity_evidence(evidence_path)
    return StructuredCorpusBuilder().build(
        collection_root,
        inventory,
        evidence_by_sha256=by_sha,
        evidence_by_inventory_id=by_id,
        software_commit=software_commit,
    )
