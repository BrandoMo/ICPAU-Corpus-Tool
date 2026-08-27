import csv
import json
import logging
import urllib.request
from collections import defaultdict
from pathlib import Path

import pytest

from icpau_corpus.catalogue import Catalogue, CatalogueRecord, load_catalogue
from icpau_corpus.collection_runner import (
    CollectionItemState,
    CollectionRunState,
    CollectionRunner,
    RetryPolicy,
    RunCompatibilityError,
    build_download_queue,
    safe_portal_relative_path,
    summarize_download_queue,
)
from icpau_corpus.models import CookieHeader, DownloadOutcome, DownloadResult
from icpau_corpus.paths import DEFAULT_SCOPE_FILE, PROJECT_ROOT
from icpau_corpus.planner import CollectionPlan, PlannedRecord, build_collection_plan
from icpau_corpus.scope import ScopeDecision, ScopeDecisionValue


COOKIE = CookieHeader("session=fake-secret-value", 1)


def generated_plan(tmp_path: Path, count: int = 3, *, duplicate_url: bool = False) -> CollectionPlan:
    files = []
    for number in range(1, count + 1):
        url_number = 1 if duplicate_url and number == count else number
        files.append({
            "text": f"CPA Paper {number}.pdf",
            "href": f"https://icpauportal.com/online/downloads/generated/paper-{url_number}.pdf",
        })
    source = tmp_path / f"catalogue-{count}-{duplicate_url}.json"
    source.write_text(json.dumps([{
        "text": "Students",
        "nodes": [{"text": "PAST PAPERS", "nodes": [{"text": "CPA", "nodes": files}]}],
    }]), encoding="utf-8")
    return build_collection_plan(load_catalogue(source))


class FakeDownloader:
    def __init__(self, outcomes=None):
        self.outcomes = {key: list(value) for key, value in (outcomes or {}).items()}
        self.calls = []

    def __call__(self, source_url, destination, cookie):
        self.calls.append(source_url)
        sequence = self.outcomes.get(source_url, [])
        outcome = sequence.pop(0) if sequence else DownloadOutcome.DOWNLOADED_VALID
        if outcome in {DownloadOutcome.DOWNLOADED_VALID, DownloadOutcome.EXISTS_VALID}:
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"%PDF-1.4\nfixture\n%%EOF\n")
            return DownloadResult(
                source_url, destination, outcome, http_status=200, bytes_written=24,
                sha256="a" * 64, validation_status="PDF_VALID_BASIC",
            )
        return DownloadResult(
            source_url, destination, outcome,
            http_status=403 if outcome is DownloadOutcome.AUTH_FAILED else None,
            error_category=outcome.value,
            error_message=f"simulated {outcome.value}: {cookie.value}",
        )


def manual_item(record_id, url, portal_path, decision, *, archive_sha=""):
    record = CatalogueRecord(
        record_id=record_id,
        source_url=url,
        portal_path=portal_path,
        filename=PureName(portal_path),
        extension=Path(portal_path).suffix.lower(),
        directory_hierarchy=tuple(portal_path.split("/")[:-1]),
        source_metadata={},
    )
    scope = ScopeDecision(
        decision,
        reason_code=f"{decision.value}_FIXTURE",
        qualification="CPA" if decision is ScopeDecisionValue.INCLUDE else "",
        material_category="question_papers",
        archive_sha256_if_local=archive_sha,
        matched_rule_id=f"{decision.value}_FIXTURE",
    )
    return PlannedRecord(record, scope, False, record_id, False, record_id if archive_sha else "")


def PureName(value: str) -> str:
    return value.replace("\\", "/").rsplit("/", 1)[-1]


def manual_plan(tmp_path, items):
    source = tmp_path / "manual-catalogue.json"
    source.write_text("[]", encoding="utf-8")
    records = tuple(item.record for item in items)
    return CollectionPlan(Catalogue(source, "manual", records), tuple(items))


def test_queue_contains_include_only_and_excludes_never_enter(tmp_path) -> None:
    included = manual_item("include", "https://icpauportal.com/i.pdf", "Students/PAST PAPERS/CPA/i.pdf", ScopeDecisionValue.INCLUDE)
    excluded = manual_item("exclude", "https://icpauportal.com/e.pdf", "Students/PAST PAPERS/ATD/e.pdf", ScopeDecisionValue.EXCLUDE)
    queue = build_download_queue(manual_plan(tmp_path, [included, excluded]))
    assert [item.record_id for item in queue] == ["include"]


def test_review_cannot_enter_executable_queue(tmp_path) -> None:
    review = manual_item("review", "https://icpauportal.com/r.jpg", "Students/PAST PAPERS/r.jpg", ScopeDecisionValue.REVIEW)
    with pytest.raises(ValueError, match="REVIEW"):
        build_download_queue(manual_plan(tmp_path, [review]))


def test_duplicate_source_references_create_one_job_and_keep_provenance(tmp_path) -> None:
    plan = generated_plan(tmp_path, 2, duplicate_url=True)
    queue = build_download_queue(plan)
    assert len(plan.included) == 2
    assert len(queue) == 1
    assert len(queue[0].provenance_record_ids) == 2
    summary = summarize_download_queue(plan)
    assert summary["included_references"] == 2
    assert summary["unique_download_jobs"] == 1
    assert summary["duplicate_references_removed_from_physical_queue"] == 1


def test_archive_equivalent_records_create_one_physical_job(tmp_path) -> None:
    first = manual_item("a", "https://icpauportal.com/A.zip", "Students/SOLUTIONS/A.zip", ScopeDecisionValue.INCLUDE, archive_sha="f" * 64)
    second = manual_item("b", "https://icpauportal.com/a.zip", "Students/Solutions/a.zip", ScopeDecisionValue.INCLUDE, archive_sha="f" * 64)
    queue = build_download_queue(manual_plan(tmp_path, [first, second]))
    assert len(queue) == 1
    assert queue[0].provenance_record_ids == ["a", "b"]


def test_destination_planning_sanitizes_windows_names_without_flattening() -> None:
    assert safe_portal_relative_path("Students/PAST PAPERS/CPA/CON: report?.pdf") == "corpus/Students/PAST PAPERS/CPA/CON_ report_.pdf"
    assert safe_portal_relative_path("Students/SOLUTIONS/CPA/NUL.pdf").endswith("/_NUL.pdf")


def test_windows_case_insensitive_collision_gets_stable_suffix(tmp_path) -> None:
    first = manual_item("a", "https://icpauportal.com/A.pdf", "Students/CPA/Report.pdf", ScopeDecisionValue.INCLUDE)
    second = manual_item("b", "https://icpauportal.com/B.pdf", "students/cpa/report.pdf", ScopeDecisionValue.INCLUDE)
    queue = build_download_queue(manual_plan(tmp_path, [first, second]))
    assert queue[0].collision_resolved is False
    assert queue[1].collision_resolved is True
    assert queue[0].destination_relative_path.casefold() != queue[1].destination_relative_path.casefold()
    assert "__" in queue[1].destination_relative_path


def test_create_run_persists_atomic_state_and_required_artifacts(tmp_path) -> None:
    runner = CollectionRunner(FakeDownloader())
    directory = runner.create_run(generated_plan(tmp_path), tmp_path / "output", run_id="RUN_ATOMIC")
    expected = {
        "source_catalogue.json", "collection_plan.csv", "download_queue.csv",
        "collection_state.json", "download_manifest.csv", "failures.csv", "run_summary.json",
    }
    assert expected.issubset({path.name for path in directory.iterdir()})
    assert not list(directory.glob("*.part"))
    assert json.loads((directory / "collection_state.json").read_text(encoding="utf-8"))["state"] == "PLANNED"


def test_interrupted_ten_item_run_resumes_without_repeating_successes(tmp_path) -> None:
    plan = generated_plan(tmp_path, 10)
    fake = FakeDownloader()
    directory = CollectionRunner(fake).create_run(plan, tmp_path / "output")
    first = CollectionRunner(fake).execute(directory, COOKIE, max_items=4)
    assert first.state == CollectionRunState.PAUSED.value
    assert len(fake.calls) == 4
    recreated = CollectionRunner(fake)
    final = recreated.resume(directory, CookieHeader("session=new-context", 1), plan=plan)
    assert final.state == CollectionRunState.COMPLETED.value
    assert len(fake.calls) == 10
    assert len(set(fake.calls[:4]).intersection(fake.calls[4:])) == 0


def test_only_transient_failure_is_retried_and_failure_report_clears(tmp_path) -> None:
    plan = generated_plan(tmp_path, 3)
    failed_url = plan.records[1].record.source_url
    fake = FakeDownloader({failed_url: [DownloadOutcome.NETWORK_ERROR, DownloadOutcome.DOWNLOADED_VALID]})
    runner = CollectionRunner(fake)
    directory = runner.create_run(plan, tmp_path / "output")
    first = runner.execute(directory, COOKIE)
    assert first.state == CollectionRunState.COMPLETED_WITH_FAILURES.value
    assert [item.state for item in first.items] == ["DOWNLOADED_VALID", "FAILED", "DOWNLOADED_VALID"]
    final = CollectionRunner(fake).resume(directory, CookieHeader("session=fresh", 1), plan=plan)
    assert final.state == CollectionRunState.COMPLETED.value
    assert fake.calls.count(failed_url) == 2
    assert len(fake.calls) == 4
    with (directory / "failures.csv").open(encoding="utf-8", newline="") as handle:
        assert list(csv.DictReader(handle)) == []
    with (directory / "download_manifest.csv").open(encoding="utf-8", newline="") as handle:
        assert len(list(csv.DictReader(handle))) == 4


def test_auth_failure_pauses_immediately_and_resume_uses_new_context(tmp_path) -> None:
    plan = generated_plan(tmp_path, 4)
    auth_url = plan.records[1].record.source_url
    fake = FakeDownloader({auth_url: [DownloadOutcome.AUTH_FAILED, DownloadOutcome.DOWNLOADED_VALID]})
    directory = CollectionRunner(fake).create_run(plan, tmp_path / "output")
    first = CollectionRunner(fake).execute(directory, COOKIE)
    assert first.state == CollectionRunState.PAUSED_AUTH_REQUIRED.value
    assert [item.state for item in first.items] == ["DOWNLOADED_VALID", "BLOCKED", "PENDING", "PENDING"]
    assert len(fake.calls) == 2
    final = CollectionRunner(fake).resume(directory, CookieHeader("session=replacement", 1), plan=plan)
    assert final.state == CollectionRunState.COMPLETED.value
    assert len(fake.calls) == 5
    assert final.auth_pause_count == 1


def test_exists_valid_and_deterministic_failures_have_distinct_states(tmp_path) -> None:
    plan = generated_plan(tmp_path, 3)
    outcomes = {
        plan.records[0].record.source_url: [DownloadOutcome.EXISTS_VALID],
        plan.records[1].record.source_url: [DownloadOutcome.ZERO_BYTE_RESPONSE],
        plan.records[2].record.source_url: [DownloadOutcome.INVALID_CONTENT],
    }
    fake = FakeDownloader(outcomes)
    runner = CollectionRunner(fake)
    directory = runner.create_run(plan, tmp_path / "output")
    run = runner.execute(directory, COOKIE)
    assert [item.state for item in run.items] == ["EXISTS_VALID", "BLOCKED", "BLOCKED"]
    calls_before = list(fake.calls)
    resumed = CollectionRunner(fake).resume(directory, CookieHeader("session=fresh", 1), plan=plan)
    assert fake.calls == calls_before
    assert resumed.state == CollectionRunState.COMPLETED_WITH_FAILURES.value


def test_retry_limit_prevents_infinite_transient_attempts(tmp_path) -> None:
    plan = generated_plan(tmp_path, 1)
    url = plan.records[0].record.source_url
    fake = FakeDownloader({url: [DownloadOutcome.NETWORK_ERROR] * 3})
    runner = CollectionRunner(fake, retry_policy=RetryPolicy(max_attempts=2))
    directory = runner.create_run(plan, tmp_path / "output")
    runner.execute(directory, COOKIE)
    second = CollectionRunner(fake, retry_policy=RetryPolicy(max_attempts=2)).resume(directory, CookieHeader("session=fresh", 1), plan=plan)
    third = CollectionRunner(fake, retry_policy=RetryPolicy(max_attempts=2)).resume(directory, CookieHeader("session=newer", 1), plan=plan)
    assert second.items[0].attempt_count == third.items[0].attempt_count == 2
    assert fake.calls == [url, url]


def test_deterministic_download_failure_is_blocked_not_retried(tmp_path) -> None:
    plan = generated_plan(tmp_path, 1)
    url = plan.records[0].record.source_url

    class UnsafeFailure:
        calls = 0

        def __call__(self, source_url, destination, cookie):
            self.calls += 1
            return DownloadResult(
                source_url, destination, DownloadOutcome.DOWNLOAD_FAILED,
                error_category="UNSAFE_URL", error_message="deterministic rejection",
            )

    fake = UnsafeFailure()
    runner = CollectionRunner(fake)
    directory = runner.create_run(plan, tmp_path / "output")
    first = runner.execute(directory, COOKIE)
    second = CollectionRunner(fake).resume(directory, CookieHeader("session=fresh", 1), plan=plan)
    assert first.items[0].state == second.items[0].state == CollectionItemState.BLOCKED.value
    assert fake.calls == 1


def test_missing_previously_completed_file_is_safely_retried(tmp_path) -> None:
    plan = generated_plan(tmp_path, 1)
    fake = FakeDownloader()
    runner = CollectionRunner(fake)
    directory = runner.create_run(plan, tmp_path / "output")
    completed = runner.execute(directory, COOKIE)
    destination = (tmp_path / "output") / completed.items[0].destination_relative_path
    destination.unlink()
    resumed = CollectionRunner(fake).resume(directory, CookieHeader("session=fresh", 1), plan=plan)
    assert resumed.state == CollectionRunState.COMPLETED.value
    assert len(fake.calls) == 2


def test_resume_marks_valid_completed_files_exists_without_second_transfer(tmp_path) -> None:
    plan = generated_plan(tmp_path, 2)
    fake = FakeDownloader()
    runner = CollectionRunner(fake)
    directory = runner.create_run(plan, tmp_path / "output")
    completed = runner.execute(directory, COOKIE)
    assert [item.state for item in completed.items] == ["DOWNLOADED_VALID", "DOWNLOADED_VALID"]
    calls_before = list(fake.calls)
    resumed = runner.resume(directory, CookieHeader("session=fresh", 1), plan=plan)
    assert [item.state for item in resumed.items] == ["EXISTS_VALID", "EXISTS_VALID"]
    assert [item.last_outcome for item in resumed.items] == ["EXISTS_VALID", "EXISTS_VALID"]
    assert fake.calls == calls_before


def test_cooperative_pause_stops_before_dispatching_next_item(tmp_path) -> None:
    plan = generated_plan(tmp_path, 3)
    fake = FakeDownloader()
    runner = CollectionRunner(fake)
    directory = runner.create_run(plan, tmp_path / "output")
    paused = runner.execute(directory, COOKIE, should_pause=lambda: len(fake.calls) >= 1)
    assert paused.state == CollectionRunState.PAUSED.value
    assert len(fake.calls) == 1
    assert [item.state for item in paused.items] == ["DOWNLOADED_VALID", "PENDING", "PENDING"]


def test_process_restart_recovers_item_persisted_as_running(tmp_path) -> None:
    plan = generated_plan(tmp_path, 1)
    fake = FakeDownloader()
    runner = CollectionRunner(fake)
    directory = runner.create_run(plan, tmp_path / "output")
    state_path = directory / "collection_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["state"] = "RUNNING"
    state["items"][0]["state"] = "RUNNING"
    state["current_queue_item_id"] = state["items"][0]["queue_item_id"]
    state_path.write_text(json.dumps(state), encoding="utf-8")
    resumed = CollectionRunner(fake).resume(directory, CookieHeader("session=restart", 1), plan=plan)
    assert resumed.state == CollectionRunState.COMPLETED.value
    assert len(fake.calls) == 1


def test_downloader_interruption_leaves_current_item_pending_and_state_resumable(tmp_path) -> None:
    plan = generated_plan(tmp_path, 2)

    class InterruptingDownloader:
        def __call__(self, source_url, destination, cookie):
            raise RuntimeError("simulated process interruption")

    runner = CollectionRunner(InterruptingDownloader())
    directory = runner.create_run(plan, tmp_path / "output")
    with pytest.raises(RuntimeError, match="interruption"):
        runner.execute(directory, COOKIE)
    saved = runner.load_run(directory)
    assert saved.state == CollectionRunState.PAUSED.value
    assert saved.items[0].state == CollectionItemState.PENDING.value
    assert saved.items[1].state == CollectionItemState.PENDING.value


def test_cookie_absent_from_all_persisted_artifacts_and_logs(tmp_path, caplog) -> None:
    plan = generated_plan(tmp_path, 1)
    url = plan.records[0].record.source_url
    fake = FakeDownloader({url: [DownloadOutcome.AUTH_FAILED]})
    directory = CollectionRunner(fake).create_run(plan, tmp_path / "output")
    with caplog.at_level(logging.DEBUG):
        CollectionRunner(fake).execute(directory, COOKIE)
    for path in directory.iterdir():
        if path.is_file():
            assert COOKIE.value not in path.read_text(encoding="utf-8", errors="ignore")
    assert COOKIE.value not in caplog.text


def test_plan_config_and_artifact_changes_are_detected_on_resume(tmp_path) -> None:
    plan = generated_plan(tmp_path, 1)
    scope = tmp_path / "scope.yaml"
    scope.write_bytes(DEFAULT_SCOPE_FILE.read_bytes())
    runner = CollectionRunner(FakeDownloader(), scope_path=scope)
    directory = runner.create_run(plan, tmp_path / "output")
    changed_plan = generated_plan(tmp_path, 2)
    with pytest.raises(RunCompatibilityError, match="supplied collection plan"):
        runner.resume(directory, COOKIE, plan=changed_plan)
    scope.write_text(scope.read_text(encoding="utf-8") + "\n# changed\n", encoding="utf-8")
    with pytest.raises(RunCompatibilityError, match="configuration changed"):
        runner.resume(directory, COOKIE, plan=plan)


def test_modified_persisted_plan_artifact_is_detected(tmp_path) -> None:
    plan = generated_plan(tmp_path, 1)
    runner = CollectionRunner(FakeDownloader())
    directory = runner.create_run(plan, tmp_path / "output")
    with (directory / "collection_plan.csv").open("a", encoding="utf-8") as handle:
        handle.write("tampered\n")
    with pytest.raises(RunCompatibilityError, match="persisted collection plan"):
        runner.resume(directory, COOKIE, plan=plan)


def test_run_id_stable_across_resume_and_new_runs_are_unique(tmp_path) -> None:
    plan = generated_plan(tmp_path, 1)
    fake = FakeDownloader()
    runner = CollectionRunner(fake)
    first_directory = runner.create_run(plan, tmp_path / "output")
    original_id = runner.load_run(first_directory).run_id
    paused = runner.execute(first_directory, COOKIE, max_items=0)
    resumed = CollectionRunner(fake).resume(first_directory, CookieHeader("session=fresh", 1), plan=plan)
    second_directory = runner.create_run(plan, tmp_path / "output")
    assert paused.run_id == resumed.run_id == original_id
    assert runner.load_run(second_directory).run_id != original_id


def test_summary_totals_reconcile_and_progress_is_service_level(tmp_path) -> None:
    plan = generated_plan(tmp_path, 3)
    runner = CollectionRunner(FakeDownloader())
    directory = runner.create_run(plan, tmp_path / "output")
    run = runner.execute(directory, COOKIE)
    summary = json.loads((directory / "run_summary.json").read_text(encoding="utf-8"))
    assert summary["unique_download_job_count"] == 3
    assert summary["pending"] + summary["running"] + summary["downloaded_valid"] + summary["exists_valid"] + summary["failed"] + summary["blocked"] == 3
    progress = runner.progress(run)
    assert (progress.completed, progress.total, progress.pending_count) == (3, 3, 0)
    assert runner.summarize(run) == summary


def test_offline_execution_uses_injected_downloader_and_zero_network(monkeypatch, tmp_path) -> None:
    network_calls = 0

    def forbidden_network(*args, **kwargs):
        nonlocal network_calls
        network_calls += 1
        raise AssertionError("offline orchestration must not open the network")

    monkeypatch.setattr(urllib.request, "urlopen", forbidden_network)
    plan = generated_plan(tmp_path, 2)
    fake = FakeDownloader()
    runner = CollectionRunner(fake)
    directory = runner.create_run(plan, tmp_path / "output")
    runner.execute(directory, COOKIE)
    assert network_calls == 0
    assert len(fake.calls) == 2


def test_existing_fixture_with_review_is_not_executable() -> None:
    plan = build_collection_plan(load_catalogue(PROJECT_ROOT / "tests" / "fixtures" / "catalogue_pass3.json"))
    with pytest.raises(ValueError, match="REVIEW"):
        build_download_queue(plan)
