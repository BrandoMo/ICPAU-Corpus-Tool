"""Threaded local orchestration for the normal production collection workflow."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import uuid
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable

from .archive_extractor import ArchiveExtractor
from .collection_runner import (
    CollectionItemState,
    CollectionRunState,
    CollectionRunner,
    summarize_download_queue,
)
from .downloader import download_file
from .inventory import build_complete_inventory
from .models import CookieHeader
from .paths import validate_output_root
from .planner import CollectionPlan
from .structured_corpus import build_structured_for_run


class WorkflowPhase(StrEnum):
    DOWNLOAD = "DOWNLOAD"
    EXTRACTION = "EXTRACTION"
    INVENTORY = "INVENTORY"
    STRUCTURE = "STRUCTURE"
    COMPLETE = "COMPLETE"


class WorkflowError(RuntimeError):
    """Safe, user-displayable workflow error."""


@dataclass(slots=True)
class PreparedCollection:
    plan: CollectionPlan
    output_root: Path
    plan_run_directory: Path
    summary: dict[str, Any]
    queue_summary: dict[str, Any]
    start_token: str
    confirmation_token: str = ""


RunnerFactory = Callable[[], CollectionRunner]
ExtractorFactory = Callable[[], ArchiveExtractor]


def _default_runner_factory() -> CollectionRunner:
    return CollectionRunner(download_file)


def _assert_writable(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    probe = root / f".icpau_write_probe_{uuid.uuid4().hex}"
    try:
        with probe.open("xb") as handle:
            handle.write(b"writable")
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        raise WorkflowError("Choose a writable external output directory.") from exc
    finally:
        probe.unlink(missing_ok=True)


class ProductionCollectionWorkflow:
    """Owns one local worker and delegates every pipeline stage to production services."""

    def __init__(
        self,
        *,
        runner_factory: RunnerFactory = _default_runner_factory,
        extractor_factory: ExtractorFactory = ArchiveExtractor,
        inventory_builder=build_complete_inventory,
        structured_builder=build_structured_for_run,
    ) -> None:
        self._runner_factory = runner_factory
        self._extractor_factory = extractor_factory
        self._inventory_builder = inventory_builder
        self._structured_builder = structured_builder
        self._lock = threading.RLock()
        self._worker: threading.Thread | None = None
        self._pause_requested = threading.Event()
        self._prepared: PreparedCollection | None = None
        self._run_directory: Path | None = None
        self._output_root: Path | None = None
        self._phase = WorkflowPhase.DOWNLOAD.value
        self._stop_requested = False
        self._pipeline_error = ""
        self._control_token = ""

    def prepare(self, plan: CollectionPlan, output_root: Path, plan_run_directory: Path) -> dict[str, Any]:
        root = validate_output_root(output_root)
        _assert_writable(root)
        queue_summary = summarize_download_queue(plan) if plan.collection_ready else {
            "included_references": len(plan.included),
            "unique_download_jobs": 0,
            "jobs_by_extension": {},
            "jobs_by_material_category": {},
            "destination_collisions": 0,
            "duplicate_references_removed_from_physical_queue": 0,
        }
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                raise WorkflowError("A collection is already active in this application.")
            self._prepared = PreparedCollection(
                plan=plan,
                output_root=root,
                plan_run_directory=Path(plan_run_directory).resolve(),
                summary=plan.summary(),
                queue_summary=queue_summary,
                start_token=secrets.token_urlsafe(32),
            )
            return self.prepared_view(authenticated=False)

    def prepared_view(self, *, authenticated: bool) -> dict[str, Any]:
        with self._lock:
            prepared = self._prepared
            active = self._worker is not None and self._worker.is_alive()
            if prepared is None:
                return {"available": False, "start_enabled": False}
            ready = bool(prepared.plan.collection_ready and not prepared.plan.review)
            return {
                "available": True,
                "start_enabled": bool(authenticated and ready and not active),
                "collection_ready": ready,
                "review_count": len(prepared.plan.review),
                "output_writable": True,
                "output_root": str(prepared.output_root),
                "plan_run_directory": str(prepared.plan_run_directory),
                "summary": prepared.summary,
                "queue_summary": prepared.queue_summary,
                "start_token": prepared.start_token,
                "active_execution": active,
            }

    def request_confirmation(self, start_token: str, *, authenticated: bool) -> dict[str, Any]:
        with self._lock:
            prepared = self._prepared
            if prepared is None or not secrets.compare_digest(prepared.start_token, start_token):
                raise WorkflowError("Preview the collection again before starting.")
            if not authenticated:
                raise WorkflowError("Validate your ICPAU session cookie before starting collection.")
            if not prepared.plan.collection_ready or prepared.plan.review:
                raise WorkflowError("Resolve all REVIEW records before starting collection.")
            if self._worker is not None and self._worker.is_alive():
                raise WorkflowError("A collection is already active in this application.")
            prepared.confirmation_token = secrets.token_urlsafe(32)
            return {
                "confirmation_token": prepared.confirmation_token,
                "planned_download_count": prepared.queue_summary["unique_download_jobs"],
                "output_root": str(prepared.output_root),
                "scope": "CPA",
                "review_count": len(prepared.plan.review),
                "resume_policy": "Completed files are revalidated and are not downloaded again.",
            }

    def start(self, confirmation_token: str, cookie: CookieHeader) -> Path:
        with self._lock:
            prepared = self._prepared
            if prepared is None or not prepared.confirmation_token or not secrets.compare_digest(
                prepared.confirmation_token,
                confirmation_token,
            ):
                raise WorkflowError("Explicit collection confirmation is required.")
            if self._worker is not None and self._worker.is_alive():
                raise WorkflowError("A collection is already active in this application.")
            runner = self._runner_factory()
            run_directory = runner.create_run(prepared.plan, prepared.output_root)
            self._run_directory = run_directory
            self._output_root = prepared.output_root
            self._phase = WorkflowPhase.DOWNLOAD.value
            self._pipeline_error = ""
            self._stop_requested = False
            self._pause_requested.clear()
            self._control_token = secrets.token_urlsafe(32)
            prepared.confirmation_token = ""
            self._worker = threading.Thread(
                target=self._run_pipeline,
                args=(runner, run_directory, cookie, prepared.plan, False),
                name="icpau-collection-worker",
                daemon=True,
            )
            self._worker.start()
            return run_directory

    def resume(self, control_token: str, cookie: CookieHeader) -> None:
        with self._lock:
            self._assert_control_token(control_token)
            if self._run_directory is None:
                raise WorkflowError("Select an incomplete run before resuming.")
            if self._worker is not None and self._worker.is_alive():
                raise WorkflowError("This collection run is already active.")
            runner = self._runner_factory()
            self._phase = WorkflowPhase.DOWNLOAD.value
            self._pipeline_error = ""
            self._stop_requested = False
            self._pause_requested.clear()
            self._worker = threading.Thread(
                target=self._run_pipeline,
                args=(runner, self._run_directory, cookie, None, True),
                name="icpau-collection-worker",
                daemon=True,
            )
            self._worker.start()

    def request_pause(self, control_token: str, *, stop: bool = False) -> None:
        with self._lock:
            self._assert_control_token(control_token)
            if self._run_directory is None:
                raise WorkflowError("No collection run is selected.")
            self._stop_requested = stop
            self._pause_requested.set()
            if self._worker is None or not self._worker.is_alive():
                self._runner_factory().pause(self._run_directory)

    def wait(self, timeout: float = 10.0) -> bool:
        with self._lock:
            worker = self._worker
        if worker is None:
            return True
        worker.join(timeout)
        return not worker.is_alive()

    def discover(self, output_root: Path) -> list[dict[str, Any]]:
        root = validate_output_root(output_root)
        runs_root = root / "_metadata" / "runs"
        histories: list[dict[str, Any]] = []
        if not runs_root.is_dir():
            return histories
        runner = self._runner_factory()
        for directory in sorted((item for item in runs_root.iterdir() if item.is_dir()), reverse=True):
            state_path = directory / "collection_state.json"
            if not state_path.is_file():
                continue
            try:
                run = runner.load_run(directory)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                continue
            progress = runner.progress(run)
            histories.append({
                "run_id": run.run_id,
                "state": run.state,
                "created_at": run.created_at,
                "updated_at": run.updated_at,
                "completed": progress.completed,
                "planned": progress.total,
            })
        return histories

    def select_run(self, output_root: Path, run_id: str) -> dict[str, Any]:
        if not run_id or any(character not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-" for character in run_id):
            raise WorkflowError("The selected RUN_ID is invalid.")
        root = validate_output_root(output_root)
        directory = (root / "_metadata" / "runs" / run_id).resolve()
        expected_parent = (root / "_metadata" / "runs").resolve()
        if directory.parent != expected_parent or not (directory / "collection_state.json").is_file():
            raise WorkflowError("The selected collection run was not found.")
        self._runner_factory().load_run(directory)
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                raise WorkflowError("A collection is already active in this application.")
            self._run_directory = directory
            self._output_root = root
            self._phase = self._phase_from_artifacts(directory)
            self._control_token = secrets.token_urlsafe(32)
            self._pipeline_error = ""
            return self.progress()

    def progress(self) -> dict[str, Any]:
        with self._lock:
            directory = self._run_directory
            active = self._worker is not None and self._worker.is_alive()
            phase = self._phase
            stop_requested = self._stop_requested
            pipeline_error = self._pipeline_error
            control_token = self._control_token
            output_root = self._output_root
        if directory is None or not (directory / "collection_state.json").is_file():
            return {"available": False, "active": False, "phase": WorkflowPhase.DOWNLOAD.value}
        runner = self._runner_factory()
        run = runner.load_run(directory)
        counts = Counter(item.state for item in run.items)
        successful = {
            CollectionItemState.DOWNLOADED_VALID.value,
            CollectionItemState.EXISTS_VALID.value,
        }
        recent = sorted(run.items, key=lambda item: item.updated_at, reverse=True)
        failures = [
            {
                "filename": item.filename,
                "outcome": item.last_outcome,
                "category": item.error_category,
                "message": item.sanitized_message,
            }
            for item in recent
            if item.state in {CollectionItemState.FAILED.value, CollectionItemState.BLOCKED.value}
        ][:5]
        current = next((item.filename for item in run.items if item.queue_item_id == run.current_queue_item_id), "")
        latest = recent[0].filename if recent else ""
        inventory = self._load_json(directory / "complete_collection_report.json")
        extraction = self._load_json(directory / "extraction_state.json")
        structure = self._load_json((output_root or directory.parents[2]) / "_metadata" / "structured" / "validation_summary.json")
        can_resume = (
            not active
            and run.state in {
                CollectionRunState.PLANNED.value,
                CollectionRunState.PAUSED.value,
                CollectionRunState.PAUSED_AUTH_REQUIRED.value,
                CollectionRunState.COMPLETED_WITH_FAILURES.value,
            }
        ) or (
            not active and run.state == CollectionRunState.COMPLETED.value and phase != WorkflowPhase.COMPLETE.value
        )
        return {
            "available": True,
            "run_id": run.run_id,
            "run_state": run.state,
            "phase": phase,
            "active": active,
            "planned": len(run.items),
            "completed": sum(counts[state] for state in successful),
            "downloaded_valid": counts[CollectionItemState.DOWNLOADED_VALID.value],
            "exists_valid": counts[CollectionItemState.EXISTS_VALID.value],
            "failed": counts[CollectionItemState.FAILED.value],
            "blocked": counts[CollectionItemState.BLOCKED.value],
            "pending": counts[CollectionItemState.PENDING.value],
            "bytes_downloaded": sum(item.size_bytes for item in run.items if item.state in successful),
            "current_item": current or latest,
            "started_at": run.created_at,
            "updated_at": run.updated_at,
            "authentication_required": run.state == CollectionRunState.PAUSED_AUTH_REQUIRED.value,
            "pause_requested": self._pause_requested.is_set(),
            "stop_requested": stop_requested,
            "can_pause": active and phase == WorkflowPhase.DOWNLOAD.value,
            "can_resume": can_resume,
            "control_token": control_token,
            "recent_failures": failures,
            "pipeline_error": pipeline_error,
            "output_root": str(output_root or directory.parents[2]),
            "run_directory": str(directory),
            "download_manifest": str(directory / "download_manifest.csv"),
            "complete_inventory": str(directory / "complete_file_inventory.csv"),
            "complete_report": str(directory / "complete_collection_report.json"),
            "catalogue_references": run.catalogue_reference_count,
            "included_references": run.included_reference_count,
            "unique_planned_downloads": len(run.items),
            "extraction": extraction,
            "inventory": inventory,
            "structure": structure,
        }

    def _run_pipeline(
        self,
        runner: CollectionRunner,
        run_directory: Path,
        cookie: CookieHeader,
        plan: CollectionPlan | None,
        resume: bool,
    ) -> None:
        try:
            run = (
                runner.resume(run_directory, cookie, plan=plan, should_pause=self._pause_requested.is_set)
                if resume
                else runner.execute(run_directory, cookie, should_pause=self._pause_requested.is_set)
            )
            if run.state != CollectionRunState.COMPLETED.value:
                return
            if self._pause_requested.is_set():
                runner.pause(run_directory)
                return
            with self._lock:
                self._phase = WorkflowPhase.EXTRACTION.value
            self._extractor_factory().extract(run_directory)
            if self._pause_requested.is_set():
                return
            with self._lock:
                self._phase = WorkflowPhase.INVENTORY.value
            self._inventory_builder(run_directory)
            with self._lock:
                self._phase = WorkflowPhase.STRUCTURE.value
            self._structured_builder(run_directory)
            with self._lock:
                self._phase = WorkflowPhase.COMPLETE.value
        except Exception as exc:
            with self._lock:
                self._pipeline_error = type(exc).__name__
            try:
                runner.pause(run_directory)
            except (OSError, ValueError, TypeError):
                pass

    def _assert_control_token(self, token: str) -> None:
        if not self._control_token or not secrets.compare_digest(self._control_token, token):
            raise WorkflowError("The collection control token is missing or expired.")

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    @staticmethod
    def _phase_from_artifacts(directory: Path) -> str:
        output_root = directory.parents[2]
        inventory = directory / "complete_file_inventory.csv"
        build_metadata = output_root / "_metadata" / "structured" / "build_metadata.json"
        if inventory.is_file() and build_metadata.is_file():
            try:
                metadata = json.loads(build_metadata.read_text(encoding="utf-8"))
                digest = hashlib.sha256(inventory.read_bytes()).hexdigest()
                if metadata.get("source_inventory_sha256") == digest:
                    return WorkflowPhase.COMPLETE.value
            except (OSError, json.JSONDecodeError):
                pass
        if inventory.is_file():
            return WorkflowPhase.STRUCTURE.value
        if (directory / "extraction_state.json").is_file():
            return WorkflowPhase.EXTRACTION.value
        return WorkflowPhase.DOWNLOAD.value
