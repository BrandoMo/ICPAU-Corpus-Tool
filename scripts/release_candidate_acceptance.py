"""Generated, network-blocked release-candidate acceptance for an installed package."""

from __future__ import annotations

import hashlib
import io
import json
import socket
import urllib.request
import zipfile
from pathlib import Path

import icpau_corpus
from icpau_corpus.catalogue import Catalogue, CatalogueRecord
from icpau_corpus.collection_runner import CollectionRunner
from icpau_corpus.models import CookieHeader, DownloadOutcome, DownloadResult
from icpau_corpus.planner import CollectionPlan, PlannedRecord
from icpau_corpus.production_workflow import ProductionCollectionWorkflow
from icpau_corpus.question_bank import QuestionBankService
from icpau_corpus.scope import ScopeDecision, ScopeDecisionValue


PDF = b"%PDF-1.4\nrelease candidate generated fixture\n%%EOF\n"
SECRET = "icpau_portal_session=RC-SYNTHETIC-SECRET"


def _plan(root: Path) -> CollectionPlan:
    source = root / "generated-catalogue.json"
    source.write_text("[]", encoding="utf-8")
    definitions = (
        ("qp", "Students/PAST PAPERS/CPA/2024/May/CPA Paper 8.pdf", "question_papers", ".pdf"),
        ("qp-copy", "Students/PAST PAPERS/CPA/2024/May/copy/CPA Paper 8.pdf", "question_papers", ".pdf"),
        ("solution", "Students/SOLUTIONS/CPA/2024/May/CPA Paper 8 solution.pdf", "solutions", ".pdf"),
        ("comment", "Students/COMMENTS/CPA/2024/May/CPA Paper 8 comment.pdf", "comments", ".pdf"),
        ("morning", "Students/PAST PAPERS/CPA/2021/December/CPA Paper 18 Morning.pdf", "question_papers", ".pdf"),
        ("archive", "Students/PAST PAPERS/CPA/2021/December/CPA Paper 18 parts.zip", "question_papers", ".zip"),
        ("review", "Students/PAST PAPERS/CPA/mystery.pdf", "question_papers", ".pdf"),
    )
    records = []
    planned = []
    for identifier, portal_path, category, extension in definitions:
        record = CatalogueRecord(identifier, f"https://example.invalid/{identifier}{extension}", portal_path, Path(portal_path).name, extension, tuple(portal_path.split("/")[:-1]), {})
        scope = ScopeDecision(ScopeDecisionValue.INCLUDE, "INCLUDE_GENERATED_RC", "CPA", category, "INCLUDE_GENERATED_RC")
        records.append(record); planned.append(PlannedRecord(record, scope, False, identifier))
    catalogue = Catalogue(source, hashlib.sha256(source.read_bytes()).hexdigest(), tuple(records))
    return CollectionPlan(catalogue, tuple(planned))


class FakeDownloader:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, source_url: str, destination: Path, cookie: CookieHeader) -> DownloadResult:
        self.calls.append(source_url)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.suffix.casefold() == ".zip":
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("CPA/2021/December/CPA Paper 18 Afternoon.pdf", PDF)
            data, validation = stream.getvalue(), "ZIP_CONTAINER_VALID"
        else:
            data, validation = PDF, "PDF_VALID_BASIC"
        destination.write_bytes(data)
        return DownloadResult(source_url, destination, DownloadOutcome.DOWNLOADED_VALID, http_status=200, bytes_written=len(data), sha256=hashlib.sha256(data).hexdigest(), validation_status=validation)


def main(acceptance_root: Path) -> int:
    root = acceptance_root.resolve(); root.mkdir(parents=True, exist_ok=True)
    urllib.request.urlopen = lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("network blocked"))
    socket.create_connection = lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("network blocked"))
    plan = _plan(root); cookie = CookieHeader(SECRET, 1); fake = FakeDownloader()
    output = root / "complete-output"
    workflow = ProductionCollectionWorkflow(runner_factory=lambda: CollectionRunner(fake))
    workflow.prepare(plan, output, root / "preview")
    prepared = workflow.prepared_view(authenticated=True)
    confirmation = workflow.request_confirmation(prepared["start_token"], authenticated=True)
    workflow.start(confirmation["confirmation_token"], cookie)
    assert workflow.wait(20) and workflow.progress()["phase"] == "COMPLETE"
    service = QuestionBankService(output)
    exam = service.list_papers(year=2024, query="Financial Management")[0]
    logical_id = exam["logical_exam_id"]
    assert service.get_question_papers(logical_id) and service.get_solutions(logical_id) and service.get_comments(logical_id)
    assert service.resolve_local_file(service.get_question_papers(logical_id)[0]["document_id"]).read_bytes() == PDF
    multipart = service.list_papers(year=2021, query="18")[0]
    assert {"MORNING_MATERIAL", "AFTERNOON_QUESTIONS"}.issubset({row["component_type"] for row in service.get_question_papers(multipart["logical_exam_id"])})
    assert service.summary["status"] == "REVIEW_REQUIRED" and service.summary["review_items"] >= 1

    restart_output = root / "restart-output"; restart_fake = FakeDownloader(); runner = CollectionRunner(restart_fake)
    run = runner.create_run(plan, restart_output, run_id="RUN_RC_RESTART")
    runner.execute(run, cookie, max_items=1); assert len(restart_fake.calls) == 1
    restarted = ProductionCollectionWorkflow(runner_factory=lambda: CollectionRunner(restart_fake))
    assert restarted.discover(restart_output)[0]["state"] == "PAUSED"
    selected = restarted.select_run(restart_output, "RUN_RC_RESTART")
    restarted.resume(selected["control_token"], CookieHeader("icpau_portal_session=RC-RENEWED", 1))
    assert restarted.wait(20) and restarted.progress()["phase"] == "COMPLETE"
    assert len(restart_fake.calls) == len(plan.included)

    for path in root.rglob("*"):
        if path.is_file():
            assert "RC-SYNTHETIC-SECRET" not in path.read_text(encoding="utf-8", errors="ignore")
    result = {"version": icpau_corpus.__version__, "import_path": str(Path(icpau_corpus.__file__).resolve()), "generated_pipeline": "PASS", "question_bank_status": service.summary["status"], "qp_solution_comment_grouped": True, "multipart": True, "safe_pdf": True, "restart_resume": "PASS", "successful_files_repeated": 0, "external_network_calls": 0}
    print(json.dumps(result, indent=2, sort_keys=True)); return 0


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(); parser.add_argument("acceptance_root", type=Path)
    raise SystemExit(main(parser.parse_args().acceptance_root))
