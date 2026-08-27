import hashlib
import io
import json
import threading
import urllib.request
import zipfile
from pathlib import Path

import pytest

from icpau_corpus.catalogue import Catalogue, CatalogueRecord
from icpau_corpus.collection_runner import CollectionRunner
from icpau_corpus.models import CookieHeader, DownloadOutcome, DownloadResult
from icpau_corpus.paths import UnsafeOutputRootError, validate_output_root
from icpau_corpus.planner import CollectionPlan, PlannedRecord
from icpau_corpus.production_workflow import ProductionCollectionWorkflow, WorkflowError
from icpau_corpus.scope import ScopeDecision, ScopeDecisionValue


COOKIE = CookieHeader("icpau_portal_session=production-secret", 1)
PDF = b"%PDF-1.4\nproduction fixture\n%%EOF\n"


def manual_plan(tmp_path: Path, extensions=(".pdf", ".pdf", ".pdf")) -> CollectionPlan:
    source = tmp_path / "catalogue.json"
    source.write_text("[]", encoding="utf-8")
    planned = []
    records = []
    for number, extension in enumerate(extensions, start=1):
        filename = f"CPA file {number}{extension}"
        category = "solutions" if extension == ".zip" else "question_papers"
        portal_path = f"Students/{'SOLUTIONS' if extension == '.zip' else 'PAST PAPERS'}/CPA/{filename}"
        record = CatalogueRecord(
            record_id=f"rec_{number}",
            source_url=f"https://icpauportal.com/generated/file-{number}{extension}",
            portal_path=portal_path,
            filename=filename,
            extension=extension,
            directory_hierarchy=tuple(portal_path.split("/")[:-1]),
            source_metadata={},
        )
        scope = ScopeDecision(
            ScopeDecisionValue.INCLUDE,
            reason_code="INCLUDE_FIXTURE",
            qualification="CPA",
            material_category=category,
            matched_rule_id="INCLUDE_FIXTURE",
        )
        records.append(record)
        planned.append(PlannedRecord(record, scope, False, record.record_id))
    return CollectionPlan(Catalogue(source, "fixture", tuple(records)), tuple(planned))


def review_plan(tmp_path: Path) -> CollectionPlan:
    plan = manual_plan(tmp_path, (".pdf",))
    item = plan.records[0]
    review = ScopeDecision(
        ScopeDecisionValue.REVIEW,
        reason_code="REVIEW_FIXTURE",
        matched_rule_id="REVIEW_FIXTURE",
    )
    return CollectionPlan(plan.catalogue, (PlannedRecord(item.record, review, False, item.record.record_id),))


class FakeDownloader:
    def __init__(self, outcomes=None, *, block_first=False):
        self.outcomes = list(outcomes or [])
        self.calls = []
        self.started = threading.Event()
        self.release = threading.Event()
        self.block_first = block_first

    def __call__(self, source_url, destination, cookie):
        self.calls.append(source_url)
        if self.block_first and len(self.calls) == 1:
            self.started.set()
            assert self.release.wait(5)
        outcome = self.outcomes.pop(0) if self.outcomes else DownloadOutcome.DOWNLOADED_VALID
        if outcome is not DownloadOutcome.DOWNLOADED_VALID:
            return DownloadResult(
                source_url,
                destination,
                outcome,
                http_status=403 if outcome is DownloadOutcome.AUTH_FAILED else None,
                error_category=outcome.value,
                error_message=f"sanitized failure accidentally containing production-secret",
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.suffix == ".zip":
            payload = io.BytesIO()
            with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("CPA/solution.pdf", PDF)
            data = payload.getvalue()
            validation = "ZIP_CONTAINER_VALID"
        else:
            data = PDF
            validation = "PDF_VALID_BASIC"
        destination.write_bytes(data)
        return DownloadResult(
            source_url,
            destination,
            DownloadOutcome.DOWNLOADED_VALID,
            http_status=200,
            bytes_written=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            validation_status=validation,
        )


def prepared_service(tmp_path, fake, plan=None):
    service = ProductionCollectionWorkflow(runner_factory=lambda: CollectionRunner(fake))
    active_plan = plan or manual_plan(tmp_path)
    output = tmp_path / "output"
    service.prepare(active_plan, output, tmp_path / "preview")
    prepared = service.prepared_view(authenticated=True)
    confirmation = service.request_confirmation(prepared["start_token"], authenticated=True)
    return service, active_plan, output, confirmation


def test_start_requires_ready_plan_authentication_and_explicit_confirmation(tmp_path) -> None:
    fake = FakeDownloader()
    service = ProductionCollectionWorkflow(runner_factory=lambda: CollectionRunner(fake))
    output = tmp_path / "output"
    service.prepare(review_plan(tmp_path), output, tmp_path / "preview")
    assert service.prepared_view(authenticated=True)["start_enabled"] is False
    with pytest.raises(WorkflowError, match="REVIEW"):
        service.request_confirmation(service.prepared_view(authenticated=True)["start_token"], authenticated=True)

    (tmp_path / "ready").mkdir(exist_ok=True)
    ready = manual_plan(tmp_path / "ready")
    service.prepare(ready, output, tmp_path / "preview-ready")
    assert service.prepared_view(authenticated=False)["start_enabled"] is False
    assert service.prepared_view(authenticated=True)["start_enabled"] is True
    with pytest.raises(WorkflowError, match="confirmation"):
        service.start("", COOKIE)


def test_background_completion_runs_extraction_inventory_and_count_separation(monkeypatch, tmp_path) -> None:
    network_calls = 0

    def forbidden(*args, **kwargs):
        nonlocal network_calls
        network_calls += 1
        raise AssertionError("automated workflow tests must not use the network")

    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    fake = FakeDownloader()
    service, _, output, confirmation = prepared_service(tmp_path, fake, manual_plan(tmp_path, (".pdf", ".zip")))
    run_directory = service.start(confirmation["confirmation_token"], COOKIE)
    assert service.wait()
    progress = service.progress()
    assert network_calls == 0
    assert progress["phase"] == "COMPLETE"
    assert progress["run_state"] == "COMPLETED"
    assert progress["catalogue_references"] == 2
    assert progress["unique_planned_downloads"] == 2
    assert progress["inventory"]["downloaded_source_files"] == 2
    assert progress["inventory"]["target_members_extracted"] == 1
    assert progress["inventory"]["complete_physical_collection_files"] == 3
    assert progress["inventory"]["archives_processed"] == 1
    assert len(fake.calls) == 2
    assert (run_directory / "extraction_manifest.csv").is_file()
    assert (run_directory / "complete_file_inventory.csv").is_file()
    assert progress["structure"]["status"] in {"READY", "REVIEW_REQUIRED"}
    assert (output / "_metadata" / "structured" / "build_metadata.json").is_file()
    for path in output.rglob("*"):
        if path.is_file():
            assert COOKIE.value not in path.read_text(encoding="utf-8", errors="ignore")
            assert "production-secret" not in path.read_text(encoding="utf-8", errors="ignore")


def test_double_start_is_guarded_while_background_worker_is_active(tmp_path) -> None:
    fake = FakeDownloader(block_first=True)
    service, _, _, confirmation = prepared_service(tmp_path, fake)
    service.start(confirmation["confirmation_token"], COOKIE)
    assert fake.started.wait(2)
    with pytest.raises(WorkflowError):
        service.start(confirmation["confirmation_token"], COOKIE)
    fake.release.set()
    assert service.wait()
    assert len(fake.calls) == 3


def test_pause_settles_current_file_and_resume_keeps_same_run_id(tmp_path) -> None:
    fake = FakeDownloader(block_first=True)
    service, plan, _, confirmation = prepared_service(tmp_path, fake)
    run_directory = service.start(confirmation["confirmation_token"], COOKIE)
    assert fake.started.wait(2)
    token = service.progress()["control_token"]
    service.request_pause(token)
    fake.release.set()
    assert service.wait()
    paused = service.progress()
    assert paused["run_state"] == "PAUSED"
    assert paused["completed"] == 1
    assert paused["pending"] == 2
    original_run_id = paused["run_id"]
    service.resume(token, CookieHeader("icpau_portal_session=renewed", 1))
    assert service.wait()
    final = service.progress()
    assert final["run_id"] == original_run_id
    assert final["phase"] == "COMPLETE"
    assert len(fake.calls) == 3
    assert CollectionRunner(fake).load_run(run_directory).run_id == original_run_id


def test_auth_failure_pauses_and_new_cookie_resumes_same_run(tmp_path) -> None:
    fake = FakeDownloader([DownloadOutcome.AUTH_FAILED])
    service, _, _, confirmation = prepared_service(tmp_path, fake)
    service.start(confirmation["confirmation_token"], COOKIE)
    assert service.wait()
    paused = service.progress()
    assert paused["run_state"] == "PAUSED_AUTH_REQUIRED"
    assert paused["authentication_required"] is True
    run_id = paused["run_id"]
    service.resume(paused["control_token"], CookieHeader("icpau_portal_session=new-secret", 1))
    assert service.wait()
    final = service.progress()
    assert final["run_id"] == run_id
    assert final["phase"] == "COMPLETE"
    assert len(fake.calls) == 4
    assert "production-secret" not in json.dumps(final["recent_failures"])


def test_restart_discovers_selects_and_resumes_without_repeating_success(tmp_path) -> None:
    fake = FakeDownloader()
    plan = manual_plan(tmp_path)
    output = tmp_path / "output"
    runner = CollectionRunner(fake)
    run_directory = runner.create_run(plan, output, run_id="RUN_RESTART")
    runner.execute(run_directory, COOKIE, max_items=1)
    assert len(fake.calls) == 1

    restarted = ProductionCollectionWorkflow(runner_factory=lambda: CollectionRunner(fake))
    history = restarted.discover(output)
    assert history[0]["run_id"] == "RUN_RESTART"
    assert history[0]["state"] == "PAUSED"
    assert (history[0]["completed"], history[0]["planned"]) == (1, 3)
    selected = restarted.select_run(output, "RUN_RESTART")
    restarted.resume(selected["control_token"], CookieHeader("icpau_portal_session=restart", 1))
    assert restarted.wait()
    final = restarted.progress()
    assert final["run_id"] == "RUN_RESTART"
    assert final["phase"] == "COMPLETE"
    assert len(fake.calls) == 3


def test_stop_is_resumable_and_never_deletes_existing_artifacts(tmp_path) -> None:
    fake = FakeDownloader(block_first=True)
    service, _, _, confirmation = prepared_service(tmp_path, fake)
    run_directory = service.start(confirmation["confirmation_token"], COOKIE)
    assert fake.started.wait(2)
    token = service.progress()["control_token"]
    service.request_pause(token, stop=True)
    fake.release.set()
    assert service.wait()
    progress = service.progress()
    assert progress["run_state"] == "PAUSED"
    assert progress["stop_requested"] is True
    assert (run_directory / "collection_state.json").is_file()
    assert (run_directory / "download_manifest.csv").is_file()


def test_protected_reference_workspace_name_is_rejected(tmp_path) -> None:
    with pytest.raises(UnsafeOutputRootError, match="protected"):
        validate_output_root(tmp_path / "ICPAU_All_Downloads" / "new-output")
