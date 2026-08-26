import csv
import json
import urllib.request

from fastapi.testclient import TestClient

from icpau_corpus import app as app_module
from icpau_corpus import downloader
from icpau_corpus.catalogue import load_catalogue
from icpau_corpus.paths import PROJECT_ROOT
from icpau_corpus.planner import build_collection_plan, write_plan_artifacts


FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "catalogue_pass3.json"


def fixture_plan():
    return build_collection_plan(load_catalogue(FIXTURE))


def test_plan_counts_reconcile_and_duplicate_url_is_counted_once() -> None:
    plan = fixture_plan()
    summary = plan.summary()
    assert summary["total_references"] == 10
    assert summary["total_references"] == (
        summary["included_references"]
        + summary["excluded_references"]
        + summary["review_references"]
    )
    assert summary["included_references"] == 5
    assert summary["excluded_references"] == 4
    assert summary["review_references"] == 1
    assert summary["unique_source_urls"] == 9
    assert summary["duplicate_catalogue_references"] == 1
    assert summary["duplicate_archive_content_references"] == 0
    assert summary["unique_download_urls"] == 4
    assert summary["estimated_distinct_source_downloads"] == 4
    assert summary["collection_ready"] is False
    duplicate = next(item for item in plan.records if item.is_duplicate_reference)
    assert duplicate.canonical_source_url_reference != duplicate.record.record_id


def test_plan_artifacts_include_every_exclusion_and_review(tmp_path) -> None:
    plan = fixture_plan()
    artifacts = write_plan_artifacts(plan, tmp_path / "external", run_id="FIXTURE_PASS3")
    with artifacts.collection_plan.open(encoding="utf-8", newline="") as handle:
        all_rows = list(csv.DictReader(handle))
    with artifacts.exclusions.open(encoding="utf-8", newline="") as handle:
        excluded_rows = list(csv.DictReader(handle))
    with artifacts.review_required.open(encoding="utf-8", newline="") as handle:
        review_rows = list(csv.DictReader(handle))
    summary = json.loads(artifacts.plan_summary.read_text(encoding="utf-8"))
    assert len(all_rows) == 10
    assert len(excluded_rows) == len(plan.excluded) == 4
    assert len(review_rows) == len(plan.review) == 1
    assert {row["record_id"] for row in excluded_rows} == {item.record.record_id for item in plan.excluded}
    assert {row["record_id"] for row in review_rows} == {item.record.record_id for item in plan.review}
    assert summary["known_total_bytes"] == 1690
    assert {path.name for path in artifacts.run_directory.iterdir()} == {
        "source_catalogue.json",
        "collection_plan.csv",
        "exclusions.csv",
        "review_required.csv",
        "plan_summary.json",
    }


def test_ui_preview_performs_no_network_or_download(monkeypatch, tmp_path) -> None:
    calls = {"network": 0, "downloader": 0, "source_downloads": 0}

    def fail_network(*args, **kwargs):
        calls["network"] += 1
        raise AssertionError("offline preview must not use the network")

    def fail_download(*args, **kwargs):
        calls["downloader"] += 1
        calls["source_downloads"] += 1
        raise AssertionError("offline preview must not call the downloader")

    monkeypatch.setattr(urllib.request, "urlopen", fail_network)
    monkeypatch.setattr(downloader, "download_file", fail_download)
    response = TestClient(app_module.app).post(
        "/preview",
        data={
            "catalogue_file": str(FIXTURE),
            "output_directory": str(tmp_path / "external"),
        },
    )
    assert response.status_code == 200
    assert calls == {"network": 0, "downloader": 0, "source_downloads": 0}
    assert "NO FILES HAVE BEEN DOWNLOADED" in response.text


def test_collection_ready_true_only_when_no_review_records() -> None:
    plan = fixture_plan()
    complete = type(plan)(catalogue=plan.catalogue, records=tuple(item for item in plan.records if item not in plan.review))
    assert plan.collection_ready is False
    assert complete.collection_ready is True
    assert complete.summary()["collection_ready"] is True
