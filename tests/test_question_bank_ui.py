from __future__ import annotations

import csv
import hashlib
import threading
from pathlib import Path

from fastapi.testclient import TestClient

import icpau_corpus.app as app_module
from icpau_corpus.question_bank_workflow import QuestionBankWorkflow
from icpau_corpus.structured_corpus import AssetStatus, IdentityEvidence, StructuredCorpusBuilder

FIELDS = ("inventory_id", "relative_path", "file_name", "extension", "size_bytes", "sha256", "origin", "source_url", "source_catalogue_record_id", "parent_archive_relative_path", "parent_archive_sha256", "archive_member_chain", "archive_member_path", "qualification", "material_category", "run_id")
PDF = b"%PDF-1.4\n% generated local fixture\n"


def _row(identifier: str, path: str, category: str, digest: str = "") -> dict[str, str]:
    return {"inventory_id": identifier, "relative_path": path, "file_name": Path(path).name, "extension": ".pdf", "size_bytes": str(len(PDF)), "sha256": digest or hashlib.sha256(identifier.encode()).hexdigest(), "origin": "DOWNLOADED_SOURCE", "source_url": "https://example.invalid/local-fixture.pdf", "source_catalogue_record_id": identifier, "parent_archive_relative_path": "", "parent_archive_sha256": "", "archive_member_chain": "", "archive_member_path": "", "qualification": "CPA", "material_category": category, "run_id": "RUN_FIXTURE"}


def _fixture(root: Path, *, review: bool = True) -> None:
    duplicate = "d" * 64
    rows = [
        _row("qp8", "corpus/CPA/2024/May/CPA Paper 8.pdf", "question_papers", duplicate),
        _row("qp8copy", "corpus/CPA/2024/May/copy/CPA Paper 8.pdf", "question_papers", duplicate),
        _row("sol8", "corpus/CPA/2024/May/CPA Paper 8 solution.pdf", "solutions"),
        _row("comment8", "corpus/CPA/2024/May/CPA Paper 8 comment.pdf", "comments"),
        _row("report", "corpus/CPA/2024/May/CPA Examiners Report.pdf", "comments"),
        _row("qp9", "corpus/CPA/2024/May/CPA Paper 9.pdf", "question_papers"),
        _row("morning", "corpus/CPA/2021/December/CPA Paper 18 Morning.pdf", "question_papers"),
        _row("afternoon", "corpus/CPA/2021/December/CPA Paper 18 Afternoon.pdf", "question_papers"),
        _row("alternate", "corpus/CPA/2022/June/CPA Paper 8 solution alternate.pdf", "solutions"),
        _row("partial", "corpus/CPA/2015/June/CPA Paper 5 solution partial.pdf", "solutions"),
        _row("adjacent", "corpus/CPA/2017/June/CPA Paper 8.pdf", "question_papers"),
    ]
    if review:
        rows.append(_row("mystery", "corpus/mystery.pdf", ""))
    run = root / "_metadata" / "runs" / "RUN_FIXTURE"; run.mkdir(parents=True)
    inventory = run / "complete_file_inventory.csv"
    with inventory.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n"); writer.writeheader(); writer.writerows(rows)
    for row in rows:
        target = root / row["relative_path"]; target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(PDF)
    StructuredCorpusBuilder().build(root, inventory, evidence_by_inventory_id={"alternate": IdentityEvidence(asset_status=AssetStatus.ALTERNATE_COPY.value), "partial": IdentityEvidence(asset_status=AssetStatus.PARTIAL_COPY.value)}, generated_at="2026-08-27T00:00:00+00:00")


def _client(monkeypatch, root: Path) -> TestClient:
    workflow = QuestionBankWorkflow(); workflow.select(root); monkeypatch.setattr(app_module, "question_bank_workflow", workflow)
    return TestClient(app_module.app)


def test_not_built_and_normal_build_need_no_cli_or_network(tmp_path: Path, monkeypatch) -> None:
    workflow = QuestionBankWorkflow(); monkeypatch.setattr(app_module, "question_bank_workflow", workflow); client = TestClient(app_module.app)
    assert "NOT BUILT" in client.get("/question-bank").text
    root = tmp_path / "collection"; _fixture(root, review=False); (root / "_metadata" / "structured").rename(root / "_metadata" / "old-structured")
    assert client.post("/question-bank/build", data={"output_directory": str(root)}).status_code == 200
    assert workflow.wait(5) and workflow.state()["status"] == "READY"


def test_landing_filters_availability_and_pagination(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "collection"; _fixture(root); client = _client(monkeypatch, root)
    page = client.get("/question-bank"); assert page.status_code == 200 and "REVIEW REQUIRED" in page.text and "Review queue (1)" in page.text
    filtered = client.get("/question-bank", params={"year": "2024", "paper_number": "8", "has_solution": "true"})
    assert "Financial Management" in filtered.text and "Paper 9" not in filtered.text
    service = app_module.question_bank_workflow.service(); assert service is not None
    level = service.list_papers(year=2024, query="8")[0]["level"]
    assert "Financial Management" in client.get("/question-bank", params={"level": level, "paper_name": "financial manage"}).text
    paged = client.get("/question-bank", params={"page_size": 1}); assert "Page 1 of" in paged.text and "Next" in paged.text


def test_detail_prefers_assets_and_audit_preserves_other_copies(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "collection"; _fixture(root); client = _client(monkeypatch, root)
    service = app_module.question_bank_workflow.service(); assert service is not None; exam = service.list_papers(year=2024, query="8")[0]
    preferred = client.get(f"/question-bank/exams/{exam['logical_exam_id']}")
    assert all(label in preferred.text for label in ("Question papers", "Solutions", "Comments", "Other material")) and "EXACT DUPLICATE" not in preferred.text
    assert "CPA Examiners Report.pdf" in preferred.text
    assert "EXACT DUPLICATE" in client.get(f"/question-bank/exams/{exam['logical_exam_id']}?all_copies=true").text
    alternate = service.list_papers(year=2022, query="8")[0]
    assert "ALTERNATE COPY" in client.get(f"/question-bank/exams/{alternate['logical_exam_id']}?all_copies=true").text
    partial = service.list_papers(year=2015, query="5")[0]
    assert "PARTIAL COPY" in client.get(f"/question-bank/exams/{partial['logical_exam_id']}?all_copies=true").text


def test_multipart_and_adjacent_month_evidence_are_visible(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "collection"; _fixture(root); client = _client(monkeypatch, root)
    service = app_module.question_bank_workflow.service(); assert service is not None; multipart = service.list_papers(year=2021, query="18")[0]
    detail = client.get(f"/question-bank/exams/{multipart['logical_exam_id']}").text
    assert "MORNING MATERIAL" in detail and "AFTERNOON QUESTIONS" in detail
    assert "physical label: June" in client.get("/question-bank", params={"year": "2017", "sitting": "May"}).text


def test_review_queue_is_reachable_and_does_not_guess(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "collection"; _fixture(root); response = _client(monkeypatch, root).get("/question-bank/review")
    assert response.status_code == 200 and "mystery.pdf" in response.text and "YEAR_UNRESOLVED" in response.text


def test_document_route_uses_safe_ids_and_handles_missing_or_unsafe_files(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "collection"; _fixture(root); client = _client(monkeypatch, root)
    service = app_module.question_bank_workflow.service(); assert service is not None; document = next(row for row in service.documents if row["document_type"] == "QUESTION_PAPER")
    response = client.get(f"/documents/{document['document_id']}"); assert response.status_code == 200 and response.content == PDF and response.headers["content-type"] == "application/pdf"
    assert client.get("/documents/not-a-real-id").status_code == 404
    original = document["physical_path"]; document["physical_path"] = "../outside.pdf"; assert client.get(f"/documents/{document['document_id']}").status_code == 403
    document["physical_path"] = original; (root / original).unlink(); assert client.get(f"/documents/{document['document_id']}").status_code == 404


def test_collection_switching_replaces_in_memory_service(tmp_path: Path, monkeypatch) -> None:
    first = tmp_path / "first"; second = tmp_path / "second"; _fixture(first); _fixture(second, review=False); client = _client(monkeypatch, first)
    assert "REVIEW REQUIRED" in client.get("/question-bank").text
    response = client.post("/question-bank/select", data={"output_directory": str(second)})
    assert response.status_code == 200 and "READY" in response.text and "REVIEW REQUIRED" not in response.text


def test_building_and_invalid_states_are_explicit(tmp_path: Path) -> None:
    root = tmp_path / "collection"; _fixture(root)
    release = threading.Event()

    def blocked_builder(run: Path) -> dict[str, object]:
        release.wait(2)
        return {"run": str(run)}

    workflow = QuestionBankWorkflow(builder=blocked_builder)
    workflow.build(root)
    assert workflow.state()["status"] == "BUILDING"
    release.set(); assert workflow.wait(5)

    def failed_builder(run: Path) -> dict[str, object]:
        raise RuntimeError("sensitive details must not be exposed")

    failed = QuestionBankWorkflow(builder=failed_builder); failed.build(root)
    assert failed.wait(5) and failed.state()["status"] == "INVALID"
    assert "sensitive details" not in failed.state()["message"]


def test_absolute_outside_root_document_path_is_rejected(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "collection"; _fixture(root); client = _client(monkeypatch, root)
    service = app_module.question_bank_workflow.service(); assert service is not None
    document = service.documents[0]; outside = tmp_path / "outside.pdf"; outside.write_bytes(PDF)
    document["physical_path"] = str(outside)
    assert client.get(f"/documents/{document['document_id']}").status_code == 403


def test_incomplete_structured_exports_are_invalid(tmp_path: Path) -> None:
    root = tmp_path / "collection"; _fixture(root)
    (root / "_metadata" / "structured" / "relationships.csv").unlink()
    workflow = QuestionBankWorkflow(); state = workflow.select(root)
    assert state["status"] == "INVALID" and workflow.service() is None
