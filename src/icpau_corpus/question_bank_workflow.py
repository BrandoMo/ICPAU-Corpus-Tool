"""In-memory selection and background build control for the local question bank."""

from __future__ import annotations

import csv
import json
import threading
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable

from .paths import validate_output_root
from .question_bank import QuestionBankService
from .structured_corpus import build_structured_for_run


class QuestionBankStatus(StrEnum):
    NOT_BUILT = "NOT_BUILT"
    BUILDING = "BUILDING"
    READY = "READY"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    INVALID = "INVALID"


class QuestionBankWorkflowError(RuntimeError):
    """Safe user-facing question-bank workflow error."""


Builder = Callable[[Path], dict[str, Any]]


class QuestionBankWorkflow:
    def __init__(self, builder: Builder = build_structured_for_run) -> None:
        self._builder = builder
        self._lock = threading.RLock()
        self._root: Path | None = None
        self._service: QuestionBankService | None = None
        self._status = QuestionBankStatus.NOT_BUILT.value
        self._message = ""
        self._worker: threading.Thread | None = None

    def select(self, collection_root: Path) -> dict[str, Any]:
        root = validate_output_root(collection_root)
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                raise QuestionBankWorkflowError("A question-bank build is already active.")
            self._root = root
            self._load_selected()
            return self.state()

    def build(self, collection_root: Path | None = None) -> Path:
        root = validate_output_root(collection_root) if collection_root is not None else self._root
        if root is None:
            raise QuestionBankWorkflowError("Select a collection output root first.")
        run_directory = self._latest_inventory_run(root)
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                raise QuestionBankWorkflowError("A question-bank build is already active.")
            self._root = root
            self._status = QuestionBankStatus.BUILDING.value
            self._message = "Building the question-bank index from the complete physical inventory."
            self._worker = threading.Thread(
                target=self._build_worker,
                args=(run_directory,),
                name="icpau-question-bank-builder",
                daemon=True,
            )
            self._worker.start()
        return run_directory

    def wait(self, timeout: float = 10.0) -> bool:
        with self._lock:
            worker = self._worker
        if worker is None:
            return True
        worker.join(timeout)
        return not worker.is_alive()

    def state(self) -> dict[str, Any]:
        with self._lock:
            root = self._root
            service = self._service
            status = self._status
            message = self._message
            active = self._worker is not None and self._worker.is_alive()
        metadata: dict[str, Any] = {}
        source_inventory = ""
        if root is not None:
            path = root / "_metadata" / "structured" / "build_metadata.json"
            if path.is_file():
                try:
                    metadata = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    status = QuestionBankStatus.INVALID.value
            try:
                source_inventory = str(self._latest_inventory_run(root) / "complete_file_inventory.csv")
            except (OSError, QuestionBankWorkflowError):
                pass
        summary = service.summary if service is not None else {}
        return {
            "selected": root is not None,
            "collection_root": str(root) if root is not None else "",
            "status": QuestionBankStatus.BUILDING.value if active else status,
            "message": message,
            "summary": summary,
            "metadata": metadata,
            "source_inventory": source_inventory,
            "active": active,
        }

    def service(self) -> QuestionBankService | None:
        with self._lock:
            return self._service

    def _load_selected(self) -> None:
        assert self._root is not None
        structured = self._root / "_metadata" / "structured"
        if not structured.is_dir():
            self._service = None
            self._status = QuestionBankStatus.NOT_BUILT.value
            self._message = "Build the Question Bank from a completed collection inventory."
            return
        required = {
            "documents.csv", "logical_exams.csv", "relationships.csv", "asset_selection.csv",
            "review_queue.csv", "validation_summary.json", "build_metadata.json",
        }
        if any(not (structured / name).is_file() for name in required):
            self._service = None
            self._status = QuestionBankStatus.INVALID.value
            self._message = "The structured index is incomplete. Rebuild it from the complete inventory."
            return
        try:
            json.loads((structured / "build_metadata.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._service = None
            self._status = QuestionBankStatus.INVALID.value
            self._message = "The structured index metadata is invalid. Rebuild it from the complete inventory."
            return
        try:
            service = QuestionBankService(self._root)
        except (OSError, ValueError, csv.Error):
            self._service = None
            self._status = QuestionBankStatus.INVALID.value
            self._message = "The structured index is invalid or unreadable. Rebuild it from the complete inventory."
            return
        raw_status = str(service.summary.get("status", "NOT_BUILT"))
        allowed = {status.value for status in QuestionBankStatus}
        self._status = raw_status if raw_status in allowed else QuestionBankStatus.INVALID.value
        self._service = service if self._status in {QuestionBankStatus.READY.value, QuestionBankStatus.REVIEW_REQUIRED.value} else None
        self._message = "" if self._service is not None else "Build the Question Bank from a completed collection inventory."

    def _build_worker(self, run_directory: Path) -> None:
        try:
            self._builder(run_directory)
            with self._lock:
                self._load_selected()
                if self._status == QuestionBankStatus.READY.value:
                    self._message = "Question Bank is ready."
                elif self._status == QuestionBankStatus.REVIEW_REQUIRED.value:
                    self._message = "Question Bank built with visible review items."
        except Exception as exc:
            with self._lock:
                self._service = None
                self._status = QuestionBankStatus.INVALID.value
                self._message = f"Question-bank build failed safely ({type(exc).__name__}). Existing source files were not changed."

    @staticmethod
    def _latest_inventory_run(root: Path) -> Path:
        runs = root / "_metadata" / "runs"
        if not runs.is_dir():
            raise QuestionBankWorkflowError("No completed collection inventory was found under this output root.")
        candidates = [
            path for path in runs.iterdir()
            if path.is_dir() and (path / "complete_file_inventory.csv").is_file()
        ]
        if not candidates:
            raise QuestionBankWorkflowError("No completed collection inventory was found under this output root.")
        return max(candidates, key=lambda path: ((path / "complete_file_inventory.csv").stat().st_mtime_ns, path.name))
