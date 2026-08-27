"""Offline-safe collection orchestration over the established downloader API."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any
from importlib.metadata import PackageNotFoundError, version

import yaml

from .file_validation import validate_file
from .models import CookieHeader, DownloadOutcome, DownloadResult
from .paths import DEFAULT_SCOPE_FILE, PROJECT_ROOT, validate_output_root
from .planner import CollectionPlan, PlannedRecord, write_plan_artifacts


Downloader = Callable[[str, Path, CookieHeader], DownloadResult]


class CollectionItemState(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    DOWNLOADED_VALID = "DOWNLOADED_VALID"
    EXISTS_VALID = "EXISTS_VALID"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    SKIPPED_DUPLICATE_REFERENCE = "SKIPPED_DUPLICATE_REFERENCE"


class CollectionRunState(StrEnum):
    PLANNED = "PLANNED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    PAUSED_AUTH_REQUIRED = "PAUSED_AUTH_REQUIRED"
    COMPLETED = "COMPLETED"
    COMPLETED_WITH_FAILURES = "COMPLETED_WITH_FAILURES"


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    max_attempts: int = 2
    retryable_outcomes: tuple[str, ...] = (
        DownloadOutcome.NETWORK_ERROR.value,
        DownloadOutcome.DOWNLOAD_FAILED.value,
    )
    retryable_error_categories: tuple[str, ...] = (
        "NETWORK_ERROR",
        "HTTP_ERROR",
        "INCOMPLETE_RESPONSE",
    )

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least one.")


@dataclass(slots=True)
class CollectionItem:
    queue_item_id: str
    record_id: str
    canonical_catalogue_record_id: str
    provenance_record_ids: list[str]
    source_url: str
    portal_path: str
    filename: str
    extension: str
    material_category: str
    qualification: str
    scope_reason: str
    scope_rule: str
    destination_relative_path: str
    queue_position: int
    state: str = CollectionItemState.PENDING.value
    attempt_count: int = 0
    last_outcome: str = ""
    last_http_status: int | None = None
    size_bytes: int = 0
    sha256: str = ""
    validation_status: str = ""
    error_category: str = ""
    sanitized_message: str = ""
    collision_resolved: bool = False
    original_destination_relative_path: str = ""
    created_at: str = ""
    updated_at: str = ""


@dataclass(slots=True)
class CollectionRun:
    run_id: str
    state: str
    created_at: str
    updated_at: str
    catalogue_reference_count: int
    included_reference_count: int
    plan_sha256: str
    collection_plan_file_sha256: str
    source_catalogue_sha256: str
    acquisition_scope_sha256: str
    policy_version: str
    git_commit: str
    working_tree_dirty: bool
    package_version: str
    retry_policy: RetryPolicy
    items: list[CollectionItem]
    attempts: list[dict[str, Any]] = field(default_factory=list)
    auth_pause_count: int = 0
    current_queue_item_id: str = ""


@dataclass(frozen=True, slots=True)
class CollectionProgress:
    completed: int
    total: int
    current_item: str
    success_count: int
    exists_count: int
    failure_count: int
    pending_count: int
    run_state: str


class RunCompatibilityError(ValueError):
    """Raised when a resume input differs from the run's immutable snapshots."""


_INVALID_WINDOWS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_WINDOWS = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}
_SUCCESS_STATES = {CollectionItemState.DOWNLOADED_VALID.value, CollectionItemState.EXISTS_VALID.value}
_MANIFEST_FIELDS = (
    "run_id", "queue_item_id", "catalogue_record_id", "source_url",
    "destination_relative_path", "attempt_number", "outcome", "http_status",
    "size_bytes", "sha256", "validation_status", "error_category",
    "sanitized_message", "timestamp",
)


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    with temporary.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    _replace_with_retry(temporary, path)


def _replace_with_retry(temporary: Path, path: Path) -> None:
    """Tolerate brief Windows file-scanner locks without weakening atomic promotion."""
    for attempt in range(5):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.02 * (attempt + 1))


def _atomic_json(path: Path, value: object) -> None:
    _atomic_bytes(path, (json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def _atomic_csv(path: Path, fields: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    temporary = path.with_name(path.name + ".part")
    path.parent.mkdir(parents=True, exist_ok=True)
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        handle.flush()
        os.fsync(handle.fileno())
    _replace_with_retry(temporary, path)


def safe_windows_component(component: str) -> str:
    cleaned = _INVALID_WINDOWS.sub("_", component).rstrip(" .")
    if not cleaned:
        cleaned = "_"
    stem = cleaned.split(".", 1)[0].upper()
    if stem in _RESERVED_WINDOWS:
        cleaned = "_" + cleaned
    return cleaned


def safe_portal_relative_path(portal_path: str) -> str:
    components = [part for part in PurePosixPath(portal_path.replace("\\", "/")).parts if part not in {"", ".", "..", "/"}]
    if not components:
        raise ValueError("Portal path has no safe components.")
    return PurePosixPath("corpus", *(safe_windows_component(part) for part in components)).as_posix()


def _with_collision_suffix(relative_path: str, identity: str) -> str:
    path = PurePosixPath(relative_path)
    suffix = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:10]
    name = f"{path.stem}__{suffix}{path.suffix}"
    return str(path.with_name(name))


def _physical_key(item: PlannedRecord) -> str:
    if item.scope.archive_sha256_if_local:
        return "archive-sha256:" + item.scope.archive_sha256_if_local
    return "catalogue-source:" + item.canonical_source_url_reference


def _plan_payload(plan: CollectionPlan) -> list[dict[str, Any]]:
    return [
        {
            "record_id": item.record.record_id,
            "source_url": item.record.source_url,
            "portal_path": item.record.portal_path,
            "decision": item.scope.decision.value,
            "reason": item.scope.reason_code,
            "canonical_source": item.canonical_source_url_reference,
            "archive_sha256": item.scope.archive_sha256_if_local,
        }
        for item in plan.records
    ]


def plan_sha256(plan: CollectionPlan) -> str:
    data = json.dumps(_plan_payload(plan), ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return _sha256_bytes(data)


def build_download_queue(plan: CollectionPlan) -> list[CollectionItem]:
    if not plan.collection_ready:
        raise ValueError("Collection queue cannot be built while REVIEW records remain.")
    groups: dict[str, list[PlannedRecord]] = {}
    for item in plan.included:
        groups.setdefault(_physical_key(item), []).append(item)
    queue: list[CollectionItem] = []
    destinations: dict[str, str] = {}
    timestamp = _now()
    for position, (identity, provenance) in enumerate(groups.items(), start=1):
        representative = provenance[0]
        original = safe_portal_relative_path(representative.record.portal_path)
        destination = original
        collision = False
        destination_key = destination.casefold()
        if destination_key in destinations and destinations[destination_key] != identity:
            destination = _with_collision_suffix(original, identity)
            destination_key = destination.casefold()
            counter = 1
            while destination_key in destinations and destinations[destination_key] != identity:
                destination = _with_collision_suffix(original, f"{identity}:{counter}")
                destination_key = destination.casefold()
                counter += 1
            collision = True
        destinations[destination_key] = identity
        queue.append(CollectionItem(
            queue_item_id="job_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20],
            record_id=representative.record.record_id,
            canonical_catalogue_record_id=representative.canonical_archive_content_reference or representative.canonical_source_url_reference,
            provenance_record_ids=[item.record.record_id for item in provenance],
            source_url=representative.record.source_url,
            portal_path=representative.record.portal_path,
            filename=representative.record.filename,
            extension=representative.record.extension,
            material_category=representative.scope.material_category,
            qualification=representative.scope.qualification,
            scope_reason=representative.scope.reason_code,
            scope_rule=representative.scope.matched_rule_id,
            destination_relative_path=destination,
            queue_position=position,
            collision_resolved=collision,
            original_destination_relative_path=original,
            created_at=timestamp,
            updated_at=timestamp,
        ))
    return queue


def summarize_download_queue(plan: CollectionPlan) -> dict[str, Any]:
    """Return an offline construction summary without creating a run or executing jobs."""
    queue = build_download_queue(plan)
    return {
        "included_references": len(plan.included),
        "unique_download_jobs": len(queue),
        "jobs_by_extension": dict(sorted(Counter(item.extension or "<none>" for item in queue).items())),
        "jobs_by_material_category": dict(sorted(Counter(item.material_category or "<none>" for item in queue).items())),
        "destination_collisions": sum(item.collision_resolved for item in queue),
        "duplicate_references_removed_from_physical_queue": len(plan.included) - len(queue),
    }


def _git_metadata() -> tuple[str, bool]:
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT, check=True,
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "status", "--porcelain"], cwd=PROJECT_ROOT, check=True,
            capture_output=True, text=True, timeout=5,
        ).stdout.strip())
        return commit, dirty
    except (OSError, subprocess.SubprocessError):
        return "", False


def _run_to_dict(run: CollectionRun) -> dict[str, Any]:
    value = asdict(run)
    value["retry_policy"] = asdict(run.retry_policy)
    return value


def _run_from_dict(value: dict[str, Any]) -> CollectionRun:
    value = dict(value)
    value["retry_policy"] = RetryPolicy(**value["retry_policy"])
    value["items"] = [CollectionItem(**item) for item in value["items"]]
    return CollectionRun(**value)


class CollectionRunner:
    """Coordinates collection jobs; the injected downloader owns all HTTP/file transfer behavior."""

    def __init__(
        self,
        downloader: Downloader,
        *,
        retry_policy: RetryPolicy | None = None,
        scope_path: Path = DEFAULT_SCOPE_FILE,
    ) -> None:
        self.downloader = downloader
        self.scope_path = Path(scope_path)
        if retry_policy is None:
            configured = (yaml.safe_load(self.scope_path.read_text(encoding="utf-8")) or {}).get("collection_execution", {})
            retry_policy = RetryPolicy(
                max_attempts=int(configured.get("max_attempts", 2)),
                retryable_outcomes=tuple(configured.get("retryable_outcomes", RetryPolicy().retryable_outcomes)),
                retryable_error_categories=tuple(configured.get("retryable_error_categories", RetryPolicy().retryable_error_categories)),
            )
        self.retry_policy = retry_policy

    def create_run(self, plan: CollectionPlan, output_root: Path, *, run_id: str | None = None) -> Path:
        if not plan.collection_ready:
            raise ValueError("COLLECTION_READY must be true before a run can be created.")
        root = validate_output_root(output_root)
        selected_id = run_id or f"RUN_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S_%f')}_{uuid.uuid4().hex[:8]}"
        artifacts = write_plan_artifacts(plan, root, run_id=selected_id)
        run_directory = artifacts.run_directory
        scope_bytes = self.scope_path.read_bytes()
        _atomic_bytes(run_directory / "acquisition_scope_snapshot.yaml", scope_bytes)
        policy = yaml.safe_load(scope_bytes.decode("utf-8")) or {}
        commit, dirty = _git_metadata()
        created = _now()
        run = CollectionRun(
            run_id=selected_id,
            state=CollectionRunState.PLANNED.value,
            created_at=created,
            updated_at=created,
            catalogue_reference_count=len(plan.records),
            included_reference_count=len(plan.included),
            plan_sha256=plan_sha256(plan),
            collection_plan_file_sha256=_sha256_bytes(artifacts.collection_plan.read_bytes()),
            source_catalogue_sha256=plan.catalogue.source_sha256,
            acquisition_scope_sha256=_sha256_bytes(scope_bytes),
            policy_version=str(policy.get("policy_version", "")),
            git_commit=commit,
            working_tree_dirty=dirty,
            package_version=self._package_version(),
            retry_policy=self.retry_policy,
            items=build_download_queue(plan),
        )
        self._persist(run_directory, run)
        return run_directory

    def load_run(self, run_directory: Path) -> CollectionRun:
        path = Path(run_directory) / "collection_state.json"
        return _run_from_dict(json.loads(path.read_text(encoding="utf-8")))

    def resume(
        self,
        run_directory: Path,
        cookie: CookieHeader,
        *,
        plan: CollectionPlan | None = None,
        max_items: int | None = None,
        should_pause: Callable[[], bool] | None = None,
    ) -> CollectionRun:
        run = self.load_run(run_directory)
        self._assert_compatible(Path(run_directory), run, plan)
        for item in run.items:
            if item.state in _SUCCESS_STATES:
                destination = self._output_root(Path(run_directory)) / PurePosixPath(item.destination_relative_path)
                validation = validate_file(destination, item.extension)
                if not validation.valid:
                    item.state = CollectionItemState.PENDING.value
                    item.last_outcome = "COMPLETED_FILE_MISSING_OR_INVALID"
                    item.validation_status = validation.status
                    item.sanitized_message = "Previously completed file is missing or invalid; safe retry permitted."
                else:
                    item.state = CollectionItemState.EXISTS_VALID.value
                    item.last_outcome = DownloadOutcome.EXISTS_VALID.value
                    item.validation_status = validation.status
                    item.updated_at = _now()
            elif item.last_outcome == DownloadOutcome.AUTH_FAILED.value:
                item.state = CollectionItemState.PENDING.value
            elif item.state == CollectionItemState.RUNNING.value:
                item.state = CollectionItemState.PENDING.value
                item.last_outcome = "INTERRUPTED_BEFORE_RESULT"
                item.sanitized_message = "The prior process ended before a result was recorded; safe resume permitted."
            elif (
                item.state == CollectionItemState.FAILED.value
                and item.last_outcome in run.retry_policy.retryable_outcomes
                and item.error_category in run.retry_policy.retryable_error_categories
                and item.attempt_count < run.retry_policy.max_attempts
            ):
                item.state = CollectionItemState.PENDING.value
        return self.execute(
            Path(run_directory),
            cookie,
            run=run,
            max_items=max_items,
            should_pause=should_pause,
        )

    def execute(
        self,
        run_directory: Path,
        cookie: CookieHeader,
        *,
        run: CollectionRun | None = None,
        max_items: int | None = None,
        should_pause: Callable[[], bool] | None = None,
    ) -> CollectionRun:
        directory = Path(run_directory)
        active = run or self.load_run(directory)
        self._assert_compatible(directory, active, None)
        active.state = CollectionRunState.RUNNING.value
        processed = 0
        for item in active.items:
            if item.state != CollectionItemState.PENDING.value:
                continue
            if should_pause is not None and should_pause():
                active.state = CollectionRunState.PAUSED.value
                break
            if max_items is not None and processed >= max_items:
                active.state = CollectionRunState.PAUSED.value
                break
            active.current_queue_item_id = item.queue_item_id
            item.state = CollectionItemState.RUNNING.value
            item.updated_at = active.updated_at = _now()
            self._persist(directory, active)
            destination = self._output_root(directory) / PurePosixPath(item.destination_relative_path)
            try:
                result = self.downloader(item.source_url, destination, cookie)
            except Exception:
                item.state = CollectionItemState.PENDING.value
                item.sanitized_message = "Downloader execution was interrupted; item remains pending."
                active.state = CollectionRunState.PAUSED.value
                active.current_queue_item_id = ""
                active.updated_at = item.updated_at = _now()
                self._persist(directory, active)
                raise
            item.attempt_count += 1
            self._apply_result(item, result, cookie)
            active.attempts.append(self._attempt_record(active, item, result))
            processed += 1
            if result.outcome is DownloadOutcome.AUTH_FAILED:
                active.auth_pause_count += 1
                active.state = CollectionRunState.PAUSED_AUTH_REQUIRED.value
                active.current_queue_item_id = ""
                active.updated_at = item.updated_at = _now()
                self._persist(directory, active)
                return active
            self._persist(directory, active)
        else:
            active.state = (
                CollectionRunState.COMPLETED_WITH_FAILURES.value
                if any(item.state in {CollectionItemState.FAILED.value, CollectionItemState.BLOCKED.value} for item in active.items)
                else CollectionRunState.COMPLETED.value
            )
        active.current_queue_item_id = ""
        active.updated_at = _now()
        self._persist(directory, active)
        return active

    def pause(self, run_directory: Path) -> CollectionRun:
        run = self.load_run(run_directory)
        if run.state == CollectionRunState.RUNNING.value:
            run.state = CollectionRunState.PAUSED.value
        run.updated_at = _now()
        self._persist(Path(run_directory), run)
        return run

    def progress(self, run: CollectionRun) -> CollectionProgress:
        counts = Counter(item.state for item in run.items)
        return CollectionProgress(
            completed=sum(counts[state] for state in _SUCCESS_STATES),
            total=len(run.items),
            current_item=run.current_queue_item_id,
            success_count=counts[CollectionItemState.DOWNLOADED_VALID.value],
            exists_count=counts[CollectionItemState.EXISTS_VALID.value],
            failure_count=counts[CollectionItemState.FAILED.value] + counts[CollectionItemState.BLOCKED.value],
            pending_count=counts[CollectionItemState.PENDING.value],
            run_state=run.state,
        )

    def summarize(self, run: CollectionRun) -> dict[str, Any]:
        """Return the same reconciled summary persisted for service/UI consumers."""
        return self._summary(run)

    def _assert_compatible(self, directory: Path, run: CollectionRun, plan: CollectionPlan | None) -> None:
        if plan is not None and plan_sha256(plan) != run.plan_sha256:
            raise RunCompatibilityError("The supplied collection plan differs from the immutable run plan.")
        if _sha256_bytes(self.scope_path.read_bytes()) != run.acquisition_scope_sha256:
            raise RunCompatibilityError("The acquisition scope configuration changed after run creation.")
        collection_plan = directory / "collection_plan.csv"
        if _sha256_bytes(collection_plan.read_bytes()) != run.collection_plan_file_sha256:
            raise RunCompatibilityError("The persisted collection plan artifact was modified.")

    @staticmethod
    def _package_version() -> str:
        try:
            return version("icpau-corpus-tool")
        except PackageNotFoundError:
            return "0.1.0"

    @staticmethod
    def _output_root(run_directory: Path) -> Path:
        return run_directory.resolve().parents[2]

    @staticmethod
    def _sanitize(value: str, cookie: CookieHeader) -> str:
        cleaned = value.replace(cookie.value, "<redacted>") if cookie.value else value
        for pair in cookie.value.split(";"):
            _, separator, secret = pair.strip().partition("=")
            if separator and secret:
                cleaned = cleaned.replace(secret, "<redacted>")
        return re.sub(r"[\x00-\x1f\x7f]+", " ", cleaned).strip()[:500]

    def _apply_result(self, item: CollectionItem, result: DownloadResult, cookie: CookieHeader) -> None:
        states = {
            DownloadOutcome.DOWNLOADED_VALID: CollectionItemState.DOWNLOADED_VALID,
            DownloadOutcome.EXISTS_VALID: CollectionItemState.EXISTS_VALID,
            DownloadOutcome.NETWORK_ERROR: CollectionItemState.FAILED,
            DownloadOutcome.AUTH_FAILED: CollectionItemState.BLOCKED,
            DownloadOutcome.INVALID_CONTENT: CollectionItemState.BLOCKED,
            DownloadOutcome.ZERO_BYTE_RESPONSE: CollectionItemState.BLOCKED,
        }
        if result.outcome is DownloadOutcome.DOWNLOAD_FAILED:
            item.state = (
                CollectionItemState.FAILED.value
                if result.error_category in self.retry_policy.retryable_error_categories
                else CollectionItemState.BLOCKED.value
            )
        else:
            item.state = states[result.outcome].value
        item.last_outcome = result.outcome.value
        item.last_http_status = result.http_status
        item.size_bytes = result.bytes_written
        item.sha256 = result.sha256
        item.validation_status = result.validation_status
        item.error_category = self._sanitize(result.error_category, cookie)
        item.sanitized_message = self._sanitize(result.error_message, cookie)
        item.updated_at = _now()

    def _attempt_record(self, run: CollectionRun, item: CollectionItem, result: DownloadResult) -> dict[str, Any]:
        return {
            "run_id": run.run_id,
            "queue_item_id": item.queue_item_id,
            "catalogue_record_id": item.record_id,
            "source_url": item.source_url,
            "destination_relative_path": item.destination_relative_path,
            "attempt_number": item.attempt_count,
            "outcome": result.outcome.value,
            "http_status": result.http_status,
            "size_bytes": result.bytes_written,
            "sha256": result.sha256,
            "validation_status": result.validation_status,
            "error_category": item.error_category,
            "sanitized_message": item.sanitized_message,
            "timestamp": item.updated_at,
        }

    def _persist(self, directory: Path, run: CollectionRun) -> None:
        _atomic_json(directory / "collection_state.json", _run_to_dict(run))
        queue_fields = tuple(asdict(run.items[0]).keys()) if run.items else tuple(CollectionItem.__dataclass_fields__)
        queue_rows = []
        for item in run.items:
            row = asdict(item)
            row["provenance_record_ids"] = json.dumps(row["provenance_record_ids"], separators=(",", ":"))
            queue_rows.append(row)
        _atomic_csv(directory / "download_queue.csv", queue_fields, queue_rows)
        _atomic_csv(directory / "download_manifest.csv", _MANIFEST_FIELDS, run.attempts)
        failures = [
            {
                "source_url": item.source_url,
                "portal_path": item.portal_path,
                "destination_relative_path": item.destination_relative_path,
                "last_outcome": item.last_outcome,
                "attempts": item.attempt_count,
                "error_category": item.error_category,
                "sanitized_message": item.sanitized_message,
            }
            for item in run.items
            if item.state in {CollectionItemState.FAILED.value, CollectionItemState.BLOCKED.value}
        ]
        _atomic_csv(
            directory / "failures.csv",
            ("source_url", "portal_path", "destination_relative_path", "last_outcome", "attempts", "error_category", "sanitized_message"),
            failures,
        )
        _atomic_json(directory / "run_summary.json", self._summary(run))

    @staticmethod
    def _summary(run: CollectionRun) -> dict[str, Any]:
        counts = Counter(item.state for item in run.items)
        successful = [item for item in run.items if item.state in _SUCCESS_STATES]
        return {
            "run_id": run.run_id,
            "created_at": run.created_at,
            "updated_at": run.updated_at,
            "run_state": run.state,
            "catalogue_reference_count": run.catalogue_reference_count,
            "included_reference_count": run.included_reference_count,
            "unique_download_job_count": len(run.items),
            "pending": counts[CollectionItemState.PENDING.value],
            "running": counts[CollectionItemState.RUNNING.value],
            "downloaded_valid": counts[CollectionItemState.DOWNLOADED_VALID.value],
            "exists_valid": counts[CollectionItemState.EXISTS_VALID.value],
            "failed": counts[CollectionItemState.FAILED.value],
            "blocked": counts[CollectionItemState.BLOCKED.value],
            "bytes_successfully_acquired": sum(item.size_bytes for item in successful),
            "files_successfully_acquired": len(successful),
            "attempt_count": len(run.attempts),
            "auth_pause_count": run.auth_pause_count,
            "plan_sha256": run.plan_sha256,
            "collection_plan_file_sha256": run.collection_plan_file_sha256,
            "acquisition_scope_sha256": run.acquisition_scope_sha256,
            "policy_version": run.policy_version,
            "git_commit": run.git_commit,
            "working_tree_dirty": run.working_tree_dirty,
            "package_version": run.package_version,
        }
