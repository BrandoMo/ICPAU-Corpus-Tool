"""Safe, resumable, member-scoped extraction of explicitly eligible collection ZIPs."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any

from .collection_runner import safe_windows_component
from .config import load_acquisition_scope
from .file_validation import sha256_file, validate_file
from .scope import ScopeClassifier


class MemberScopeDecision(StrEnum):
    EXTRACT_TARGET_MEMBER = "EXTRACT_TARGET_MEMBER"
    SKIP_NON_TARGET_MEMBER = "SKIP_NON_TARGET_MEMBER"
    REVIEW_MEMBER = "REVIEW_MEMBER"
    NESTED_ARCHIVE_TARGET = "NESTED_ARCHIVE_TARGET"
    NESTED_ARCHIVE_NON_TARGET = "NESTED_ARCHIVE_NON_TARGET"


class ExtractionOutcome(StrEnum):
    EXTRACTED_VALID = "EXTRACTED_VALID"
    EXISTS_VALID = "EXISTS_VALID"
    SKIPPED_NON_TARGET = "SKIPPED_NON_TARGET"
    SKIPPED_SCOPE_EXCLUDED = "SKIPPED_SCOPE_EXCLUDED"
    NESTED_ARCHIVE_EXTRACTED = "NESTED_ARCHIVE_EXTRACTED"
    INVALID_ARCHIVE = "INVALID_ARCHIVE"
    UNSAFE_MEMBER_PATH = "UNSAFE_MEMBER_PATH"
    SAFETY_LIMIT_EXCEEDED = "SAFETY_LIMIT_EXCEEDED"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


class MemberCoverage(StrEnum):
    DIRECTLY_AVAILABLE = "DIRECTLY_AVAILABLE"
    ARCHIVE_ONLY = "ARCHIVE_ONLY"
    UNKNOWN_COVERAGE = "UNKNOWN_COVERAGE"


@dataclass(frozen=True, slots=True)
class ExtractionPolicy:
    recursive_enabled: bool = True
    maximum_nested_depth: int = 3
    maximum_extracted_bytes: int = 104857600
    maximum_member_count: int = 10000
    maximum_compression_ratio: int = 200
    unknown_member_action: str = "REVIEW"

    @classmethod
    def from_scope(cls) -> "ExtractionPolicy":
        data = load_acquisition_scope()["archive_extraction"]
        return cls(**{key: data[key] for key in cls.__dataclass_fields__ if key in data})


@dataclass(frozen=True, slots=True)
class ArchiveSource:
    run_id: str
    catalogue_record_id: str
    source_url: str
    archive_relative_path: str
    material_category: str = ""
    qualification: str = ""
    scope_decision: str = "INCLUDE"


MANIFEST_FIELDS = (
    "run_id", "root_archive_relative_path", "source_url", "source_catalogue_record_id",
    "archive_sha256", "parent_archive_sha256", "archive_member_chain", "member_header_offset", "member_path", "member_filename",
    "member_extension", "uncompressed_size", "compressed_size", "member_scope_decision",
    "member_scope_reason", "coverage_status", "extraction_outcome", "local_relative_path",
    "sha256", "nested_depth", "qualification", "material_category", "error_category",
    "sanitized_message",
)


def archive_sources_from_run(run_directory: Path) -> list[ArchiveSource]:
    """Select completed INCLUDE ZIP jobs from one collection run; never scan arbitrary paths."""
    state = json.loads((Path(run_directory) / "collection_state.json").read_text(encoding="utf-8"))
    sources = []
    for item in state["items"]:
        if item["extension"].lower() == ".zip" and item["state"] in {"DOWNLOADED_VALID", "EXISTS_VALID"}:
            sources.append(ArchiveSource(
                run_id=state["run_id"], catalogue_record_id=item["record_id"],
                source_url=item["source_url"], archive_relative_path=item["destination_relative_path"],
                material_category=item["material_category"], qualification=item["qualification"],
            ))
    return sources


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _atomic_json(path: Path, value: object) -> None:
    temporary = path.with_name(path.name + ".part")
    temporary.write_text(json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def _atomic_manifest(path: Path, rows: list[dict[str, Any]]) -> None:
    temporary = path.with_name(path.name + ".part")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=MANIFEST_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temporary, path)


def _unsafe_member(path: str) -> bool:
    normalized = path.replace("\\", "/")
    return (
        normalized.startswith("/") or normalized.startswith("\\")
        or bool(re.match(r"^[A-Za-z]:", normalized))
        or ".." in PurePosixPath(normalized).parts
    )


def _safe_member(path: str) -> PurePosixPath:
    return PurePosixPath(*(safe_windows_component(part) for part in PurePosixPath(path.replace("\\", "/")).parts if part not in {"", "."}))


class _PauseExtraction(Exception):
    pass


class ArchiveExtractor:
    def __init__(
        self,
        *,
        policy: ExtractionPolicy | None = None,
        coverage: dict[str, str] | None = None,
    ) -> None:
        self.policy = policy or ExtractionPolicy.from_scope()
        self.coverage = coverage or {}
        self.scope = ScopeClassifier(archive_evidence={}, non_document_image_evidence={})

    @staticmethod
    def _root_extraction_path(relative: str) -> PurePosixPath:
        path = PurePosixPath(relative)
        return path.with_name(path.stem + "__extracted")

    @staticmethod
    def _key(row: dict[str, Any]) -> tuple[str, str, str, str, str]:
        return (
            str(row["archive_sha256"]), str(row.get("archive_member_chain", "")),
            str(row["member_path"]), str(row["nested_depth"]), str(row.get("member_header_offset", "-1")),
        )

    def _walk(
        self, data: bytes, source: ArchiveSource, *, root_sha: str, archive_sha: str,
        parent_sha: str, depth: int, inherited: str, extraction_base: PurePosixPath,
        ancestry: frozenset[str], chain: str,
    ) -> None:
        if depth > self.policy.maximum_nested_depth:
            self._archive_error(source, archive_sha, ExtractionOutcome.SAFETY_LIMIT_EXCEEDED, "MAXIMUM_NESTED_DEPTH", depth, parent_sha, chain)
            return
        try:
            archive = zipfile.ZipFile(io.BytesIO(data), "r")
        except (zipfile.BadZipFile, OSError):
            self._archive_error(source, archive_sha, ExtractionOutcome.INVALID_ARCHIVE, "BAD_ZIP_CONTAINER", depth, parent_sha, chain)
            return
        with archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                if self._max_new is not None and self._new_members >= self._max_new:
                    raise _PauseExtraction
                relationship_key = (archive_sha, chain, info.filename, str(depth), str(info.header_offset))
                if relationship_key not in self._by_key:
                    self._member_count += 1
                if relationship_key not in self._by_key and self._member_count > self.policy.maximum_member_count:
                    self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, "", "", MemberScopeDecision.REVIEW_MEMBER, "MEMBER_LIMIT", ExtractionOutcome.SAFETY_LIMIT_EXCEEDED, error="MAXIMUM_MEMBER_COUNT")
                    return
                self._inspect(info, archive, source, root_sha, archive_sha, parent_sha, depth, inherited, extraction_base, ancestry, chain)

    def _inspect(self, info, archive, source, root_sha, archive_sha, parent_sha, depth, inherited, extraction_base, ancestry, chain):
        member = info.filename
        extension = PurePosixPath(member.replace("\\", "/")).suffix.lower()
        if _unsafe_member(member):
            self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, "", "", MemberScopeDecision.REVIEW_MEMBER, "UNSAFE_PATH", ExtractionOutcome.UNSAFE_MEMBER_PATH, error="UNSAFE_MEMBER_PATH")
            return
        ratio = info.file_size / max(info.compress_size, 1)
        if ratio > self.policy.maximum_compression_ratio:
            self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, "", "", MemberScopeDecision.REVIEW_MEMBER, "SAFETY_LIMIT", ExtractionOutcome.SAFETY_LIMIT_EXCEEDED, error="COMPRESSION_RATIO")
            return
        qualification = self.scope.qualification_from_member_path(member, inherited=inherited)
        if extension == ".zip":
            if qualification in {"ATD", "ATC", "CTA"}:
                self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, qualification, "", MemberScopeDecision.NESTED_ARCHIVE_NON_TARGET, "EXPLICIT_NON_TARGET_QUALIFICATION", ExtractionOutcome.SKIPPED_NON_TARGET)
                return
            decision = MemberScopeDecision.NESTED_ARCHIVE_TARGET if qualification == "CPA" else MemberScopeDecision.REVIEW_MEMBER
            nested = archive.read(info)
            nested_sha = hashlib.sha256(nested).hexdigest()
            if nested_sha in ancestry:
                self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, qualification, "", decision, "DUPLICATE_IN_ANCESTRY", ExtractionOutcome.REVIEW_REQUIRED, error="DUPLICATE_NESTED_ARCHIVE_IN_ANCESTRY")
                return
            self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, qualification, "", decision, "NESTED_ARCHIVE", ExtractionOutcome.NESTED_ARCHIVE_EXTRACTED, sha=nested_sha)
            if self.policy.recursive_enabled:
                nested_base = extraction_base / _safe_member(member).with_suffix("").with_name(_safe_member(member).stem + "__extracted")
                relation = f"{chain}!/{member}" if chain else member
                self._walk(nested, source, root_sha=root_sha, archive_sha=nested_sha, parent_sha=archive_sha, depth=depth + 1, inherited=qualification, extraction_base=nested_base, ancestry=ancestry | {nested_sha}, chain=relation)
            return
        if qualification in {"ATD", "ATC", "CTA"}:
            self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, qualification, "", MemberScopeDecision.SKIP_NON_TARGET_MEMBER, "EXPLICIT_NON_TARGET_QUALIFICATION", ExtractionOutcome.SKIPPED_NON_TARGET)
            return
        if qualification != "CPA":
            self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, "", "", MemberScopeDecision.REVIEW_MEMBER, "UNKNOWN_MEMBER_SCOPE", ExtractionOutcome.REVIEW_REQUIRED)
            return
        previous = self._by_key.get((archive_sha, chain, member, str(depth), str(info.header_offset)))
        if previous and previous.get("local_relative_path"):
            relative = PurePosixPath(previous["local_relative_path"])
            prior_path = self._output_root / relative
            if prior_path.is_file() and sha256_file(prior_path) == previous.get("sha256"):
                previous["extraction_outcome"] = ExtractionOutcome.EXISTS_VALID.value
                return
        else:
            relative = extraction_base / _safe_member(member)
            relative = self._resolve_collision(relative, archive_sha + "\x1f" + member)
        if self._total_bytes + info.file_size > self.policy.maximum_extracted_bytes:
            self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, qualification, source.material_category, MemberScopeDecision.EXTRACT_TARGET_MEMBER, "SAFETY_LIMIT", ExtractionOutcome.SAFETY_LIMIT_EXCEEDED, error="MAXIMUM_EXTRACTED_BYTES")
            return
        destination = self._output_root / relative
        temporary = destination.with_name(destination.name + ".part")
        try:
            payload = archive.read(info)
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_bytes(payload)
            validation = validate_file(temporary, extension)
            if not validation.valid:
                temporary.unlink(missing_ok=True)
                self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, qualification, source.material_category, MemberScopeDecision.EXTRACT_TARGET_MEMBER, "EXTRACTED_CONTENT_INVALID", ExtractionOutcome.EXTRACTION_FAILED, error=validation.status)
                return
            os.replace(temporary, destination)
        except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
            temporary.unlink(missing_ok=True)
            self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, qualification, source.material_category, MemberScopeDecision.EXTRACT_TARGET_MEMBER, "EXTRACTION_ERROR", ExtractionOutcome.EXTRACTION_FAILED, error=type(exc).__name__)
            return
        digest = hashlib.sha256(payload).hexdigest()
        self._total_bytes += len(payload)
        coverage = self.coverage.get(member, MemberCoverage.UNKNOWN_COVERAGE.value)
        self._record(source, root_sha, archive_sha, parent_sha, chain, info, depth, qualification, source.material_category, MemberScopeDecision.EXTRACT_TARGET_MEMBER, "EXPLICIT_CPA_QUALIFICATION", ExtractionOutcome.EXTRACTED_VALID, local=relative.as_posix(), sha=digest, coverage=coverage)

    @property
    def _output_root(self) -> Path:
        return self._active_output_root

    def _resolve_collision(self, relative: PurePosixPath, identity: str) -> PurePosixPath:
        used = {str(row.get("local_relative_path", "")).casefold() for row in self._rows if row.get("local_relative_path")}
        candidate = relative
        if candidate.as_posix().casefold() in used:
            suffix = hashlib.sha256(identity.encode()).hexdigest()[:10]
            candidate = candidate.with_name(f"{candidate.stem}__{suffix}{candidate.suffix}")
        return candidate

    def _record(self, source, root_sha, archive_sha, parent_sha, chain, info, depth, qualification, category, decision, reason, outcome, *, local="", sha="", coverage=MemberCoverage.UNKNOWN_COVERAGE.value, error=""):
        row = {
            "run_id": source.run_id, "root_archive_relative_path": source.archive_relative_path,
            "source_url": source.source_url, "source_catalogue_record_id": source.catalogue_record_id,
            "archive_sha256": archive_sha, "parent_archive_sha256": parent_sha, "archive_member_chain": chain,
            "member_header_offset": getattr(info, "header_offset", -1),
            "member_path": info.filename, "member_filename": PurePosixPath(info.filename.replace("\\", "/")).name,
            "member_extension": PurePosixPath(info.filename.replace("\\", "/")).suffix.lower(),
            "uncompressed_size": info.file_size, "compressed_size": info.compress_size,
            "member_scope_decision": decision.value, "member_scope_reason": reason,
            "coverage_status": coverage, "extraction_outcome": outcome.value,
            "local_relative_path": local, "sha256": sha, "nested_depth": depth,
            "qualification": qualification, "material_category": category or source.material_category,
            "error_category": error, "sanitized_message": error.replace("\n", " ")[:500],
        }
        key = self._key(row)
        if key in self._by_key:
            self._by_key[key].update(row)
        else:
            self._rows.append(row)
            self._by_key[key] = row
            self._new_members += 1
        _atomic_manifest(self._manifest_path, self._rows)

    def _archive_error(self, source, archive_sha, outcome, error, depth=0, parent_sha="", chain=""):
        info = type("ArchiveError", (), {"filename": "", "file_size": 0, "compress_size": 0})()
        self._record(source, archive_sha, archive_sha, parent_sha, chain, info, depth, "", source.material_category, MemberScopeDecision.REVIEW_MEMBER, error, outcome, error=error)

    def extract(self, run_directory: Path, sources: list[ArchiveSource] | None = None, *, max_new_members: int | None = None) -> list[dict[str, Any]]:
        directory = Path(run_directory).resolve()
        self._active_output_root = directory.parents[2]
        self._manifest_path = directory / "extraction_manifest.csv"
        return self._extract_impl(directory, sources, max_new_members=max_new_members)

    def _extract_impl(self, directory: Path, sources, *, max_new_members):
        selected = sources if sources is not None else archive_sources_from_run(directory)
        if any(source.scope_decision != "INCLUDE" for source in selected):
            raise ValueError("Only plan-INCLUDE archives may enter extraction.")
        rows = list(csv.DictReader(self._manifest_path.open(encoding="utf-8", newline=""))) if self._manifest_path.exists() else []
        self._rows = rows
        self._by_key = {self._key(row): row for row in rows}
        self._total_bytes = sum(
            int(row["uncompressed_size"] or 0)
            for row in rows
            if row["extraction_outcome"] in {ExtractionOutcome.EXTRACTED_VALID.value, ExtractionOutcome.EXISTS_VALID.value}
            and row.get("local_relative_path")
            and (self._active_output_root / PurePosixPath(row["local_relative_path"])).is_file()
            and sha256_file(self._active_output_root / PurePosixPath(row["local_relative_path"])) == row.get("sha256")
        )
        self._member_count = len(rows)
        self._new_members = 0
        self._max_new = max_new_members
        state_path = directory / "extraction_state.json"
        try:
            for source in selected:
                archive_path = self._active_output_root / PurePosixPath(source.archive_relative_path)
                if not archive_path.is_file():
                    self._archive_error(source, "", ExtractionOutcome.INVALID_ARCHIVE, "ARCHIVE_NOT_FOUND")
                    continue
                archive_hash = sha256_file(archive_path)
                self._walk(archive_path.read_bytes(), source, root_sha=archive_hash, archive_sha=archive_hash, parent_sha="", depth=0, inherited=source.qualification, extraction_base=self._root_extraction_path(source.archive_relative_path), ancestry=frozenset({archive_hash}), chain="")
        except _PauseExtraction:
            state = "PAUSED"
        else:
            state = "COMPLETED"
        _atomic_manifest(self._manifest_path, rows)
        _atomic_json(state_path, {"run_id": selected[0].run_id if selected else "", "state": state, "updated_at": _now(), "manifest_rows": len(rows)})
        return rows
