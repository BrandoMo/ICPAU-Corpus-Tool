"""FastAPI application for the local ICPAU Corpus Tool interface."""

import json

from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .authentication import AuthenticationService, CookieFormatError, build_ui_cookie_header
from .catalogue import CatalogueFormatError, load_catalogue
from .config import load_acquisition_scope
from .live_acceptance import InMemoryAuthenticationContext, LiveAcceptanceError, LiveAcceptanceService
from .models import AuthenticationResult, AuthenticationStatus
from .paths import STATIC_DIR, TEMPLATES_DIR, UnsafeOutputRootError, validate_output_root
from .planner import build_collection_plan, write_plan_artifacts
from .production_workflow import ProductionCollectionWorkflow, WorkflowError
from .question_bank_workflow import QuestionBankWorkflow, QuestionBankWorkflowError


app = FastAPI(title="ICPAU Corpus Tool", version="0.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATES_DIR)
authentication_service = AuthenticationService()
authentication_context = InMemoryAuthenticationContext()
live_acceptance_service = LiveAcceptanceService()
collection_workflow = ProductionCollectionWorkflow()
question_bank_workflow = QuestionBankWorkflow()


def _structure_status(output_directory: str) -> dict[str, object]:
    if not output_directory.strip():
        return {"status": "NOT BUILT"}
    try:
        root = validate_output_root(Path(output_directory))
        path = root / "_metadata" / "structured" / "validation_summary.json"
        if not path.is_file():
            return {"status": "NOT BUILT"}
        summary = json.loads(path.read_text(encoding="utf-8"))
        status = str(summary.get("status", "NOT BUILT")).replace("_", " ")
        return {**summary, "status": status}
    except (OSError, ValueError, json.JSONDecodeError, UnsafeOutputRootError):
        return {"status": "NOT BUILT"}


def _page(
    request: Request,
    message: str | None = None,
    output_directory: str = "",
    catalogue_file: str = "",
    authentication: AuthenticationResult | None = None,
    plan_summary: dict[str, object] | None = None,
    plan_run_directory: str = "",
    acceptance_result: dict[str, object] | None = None,
    start_confirmation: dict[str, object] | None = None,
    run_history: list[dict[str, object]] | None = None,
) -> HTMLResponse:
    scope = load_acquisition_scope()
    authenticated = authentication_context.is_valid
    prepared = collection_workflow.prepared_view(authenticated=authenticated)
    progress = collection_workflow.progress()
    if plan_summary is None and prepared.get("available"):
        plan_summary = prepared.get("summary")  # type: ignore[assignment]
        plan_run_directory = str(prepared.get("plan_run_directory", ""))
        output_directory = output_directory or str(prepared.get("output_root", ""))
    acceptance_plan = live_acceptance_service.preview() if authenticated else None
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "scope": ", ".join(scope["qualification"]["include"]),
            "message": message,
            "output_directory": output_directory,
            "catalogue_file": catalogue_file,
            "authentication": authentication,
            "authenticated": authenticated,
            "plan_summary": plan_summary,
            "plan_run_directory": plan_run_directory,
            "prepared": prepared,
            "start_confirmation": start_confirmation,
            "progress": progress,
            "structure": _structure_status(output_directory),
            "run_history": run_history or [],
            "acceptance_plan": acceptance_plan,
            "acceptance_confirmation": authentication_context.confirmation_token,
            "acceptance_result": acceptance_result,
        },
    )


@app.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    return _page(request)


@app.post("/validate-cookie", response_class=HTMLResponse)
def validate_cookie(
    request: Request,
    session_cookie_value: str = Form(default=""),
    additional_cookie_name: list[str] = Form(default=[]),
    additional_cookie_value: list[str] = Form(default=[]),
    output_directory: str = Form(default=""),
    catalogue_file: str = Form(default=""),
) -> HTMLResponse:
    try:
        cookie = build_ui_cookie_header(
            session_cookie_value,
            additional_cookie_name,
            additional_cookie_value,
        )
    except CookieFormatError as exc:
        authentication_context.clear()
        result = AuthenticationResult(AuthenticationStatus.INVALID_FORMAT, message=str(exc))
    else:
        result = authentication_service.validate(cookie.value)
        if result.status is AuthenticationStatus.VALID:
            authentication_context.set_valid(cookie)
        else:
            authentication_context.clear()
    return _page(request, result.message, output_directory, catalogue_file, authentication=result)


@app.post("/run-live-acceptance", response_class=HTMLResponse)
def run_live_acceptance(
    request: Request,
    acceptance_confirmation: str = Form(default=""),
) -> HTMLResponse:
    cookie = authentication_context.consume(acceptance_confirmation)
    if cookie is None:
        if authentication_context.is_valid:
            return _page(request, "Use the displayed controlled acceptance button to confirm this exact plan.")
        return _page(request, "Validate your ICPAU session cookie before controlled live acceptance.")
    try:
        result = live_acceptance_service.run(cookie)
    except LiveAcceptanceError as exc:
        return _page(request, str(exc))
    except (OSError, ValueError):
        return _page(request, "Controlled live acceptance stopped safely. Review the external acceptance artifacts.")
    status = str(result.get("live_acceptance", "INVALID"))
    return _page(
        request,
        f"Controlled live acceptance finished: {status}.",
        acceptance_result=result,
    )


@app.post("/preview", response_class=HTMLResponse)
def preview_collection(
    request: Request,
    output_directory: str = Form(default=""),
    catalogue_file: str = Form(default=""),
) -> HTMLResponse:
    if not catalogue_file.strip():
        return _page(
            request,
            "Select a local catalogue JSON file. No network request was made.",
            output_directory,
            catalogue_file,
        )
    if not output_directory.strip():
        return _page(
            request,
            "Select an external output directory for plan artifacts.",
            output_directory,
            catalogue_file,
        )
    try:
        catalogue = load_catalogue(Path(catalogue_file))
        plan = build_collection_plan(catalogue)
        artifacts = write_plan_artifacts(plan, Path(output_directory))
        collection_workflow.prepare(plan, Path(output_directory), artifacts.run_directory)
    except UnsafeOutputRootError:
        return _page(
            request,
            "Choose a writable output directory outside this repository and protected workspaces.",
            output_directory,
            catalogue_file,
        )
    except WorkflowError as exc:
        return _page(request, str(exc), output_directory, catalogue_file)
    except (OSError, CatalogueFormatError, ValueError):
        return _page(
            request,
            "The local catalogue could not be read or planned. No network request was made.",
            output_directory,
            catalogue_file,
        )
    return _page(
        request,
        "Offline collection plan created. Review it before starting collection.",
        output_directory,
        catalogue_file,
        plan_summary=plan.summary(),
        plan_run_directory=str(artifacts.run_directory),
    )


@app.post("/prepare-start", response_class=HTMLResponse)
def prepare_start(request: Request, start_token: str = Form(default="")) -> HTMLResponse:
    try:
        confirmation = collection_workflow.request_confirmation(
            start_token,
            authenticated=authentication_context.is_valid,
        )
    except WorkflowError as exc:
        return _page(request, str(exc))
    except (OSError, ValueError):
        return _page(request, "Collection could not start safely. Re-run Preview Collection and check the output directory.")
    return _page(request, "Review and explicitly confirm the collection below.", start_confirmation=confirmation)


@app.post("/start-collection", response_class=HTMLResponse)
def start_collection(
    request: Request,
    collection_confirmation: str = Form(default=""),
) -> HTMLResponse:
    cookie = authentication_context.current()
    if cookie is None:
        return _page(request, "Validate your ICPAU session cookie before starting collection.")
    try:
        run_directory = collection_workflow.start(collection_confirmation, cookie)
    except WorkflowError as exc:
        return _page(request, str(exc))
    except (OSError, ValueError):
        return _page(request, "Collection could not start safely. Re-run Preview Collection and check the output directory.")
    return _page(request, f"Collection started in the background. Run artifacts: {run_directory}")


@app.post("/pause-collection", response_class=HTMLResponse)
def pause_collection(request: Request, control_token: str = Form(default="")) -> HTMLResponse:
    try:
        collection_workflow.request_pause(control_token)
    except WorkflowError as exc:
        return _page(request, str(exc))
    return _page(request, "Pause requested. The current file will finish safely before dispatch stops.")


@app.post("/stop-collection", response_class=HTMLResponse)
def stop_collection(request: Request, control_token: str = Form(default="")) -> HTMLResponse:
    try:
        collection_workflow.request_pause(control_token, stop=True)
    except WorkflowError as exc:
        return _page(request, str(exc))
    return _page(request, "Stop requested. Existing files and manifests are retained; the run remains resumable.")


@app.post("/resume-collection", response_class=HTMLResponse)
def resume_collection(request: Request, control_token: str = Form(default="")) -> HTMLResponse:
    cookie = authentication_context.current()
    if cookie is None:
        return _page(request, "Enter and validate a current ICPAU session cookie before resuming.")
    try:
        collection_workflow.resume(control_token, cookie)
    except WorkflowError as exc:
        return _page(request, str(exc))
    except (OSError, ValueError):
        return _page(request, "The selected run could not be resumed safely.")
    return _page(request, "Collection resume started in the background with the same RUN_ID.")


@app.post("/collection-history", response_class=HTMLResponse)
def collection_history(request: Request, output_directory: str = Form(default="")) -> HTMLResponse:
    if not output_directory.strip():
        return _page(request, "Enter an external output directory to find existing runs.")
    try:
        history = collection_workflow.discover(Path(output_directory))
    except (UnsafeOutputRootError, WorkflowError, OSError):
        return _page(request, "The collection history directory is unsafe or unreadable.", output_directory)
    return _page(request, f"Found {len(history)} collection run(s).", output_directory, run_history=history)


@app.post("/select-run", response_class=HTMLResponse)
def select_run(
    request: Request,
    output_directory: str = Form(default=""),
    run_id: str = Form(default=""),
) -> HTMLResponse:
    try:
        collection_workflow.select_run(Path(output_directory), run_id)
    except (UnsafeOutputRootError, WorkflowError, OSError, ValueError):
        return _page(request, "The selected run is unavailable or incompatible.", output_directory)
    return _page(request, f"Selected resumable run {run_id}.", output_directory)


@app.get("/api/collection-progress")
def collection_progress() -> dict[str, object]:
    return collection_workflow.progress()


def _question_bank_page(
    request: Request,
    *,
    message: str = "",
    year: str = "",
    sitting: str = "",
    level: str = "",
    paper_number: str = "",
    paper_name: str = "",
    has_qp: bool = False,
    has_solution: bool = False,
    has_comment: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> HTMLResponse:
    state = question_bank_workflow.state()
    service = question_bank_workflow.service()
    results = {"items": [], "total": 0, "page": 1, "page_size": page_size, "pages": 1}
    years: list[int] = []
    sittings: list[str] = []
    levels: list[str] = []
    if service is not None:
        results = service.search_exams(
            year=year, sitting=sitting, level=level, paper_number=paper_number,
            paper_name=paper_name, has_qp=has_qp, has_solution=has_solution,
            has_comment=has_comment, page=page, page_size=page_size,
        )
        years = service.list_years()
        sittings = service.list_sittings(int(year) if year.isdigit() else None)
        levels = service.list_levels()
    return templates.TemplateResponse(request=request, name="question_bank.html", context={
        "state": state, "message": message, "results": SimpleNamespace(**results),
        "years": years, "sittings": sittings, "levels": levels,
        "filters": {"year": year, "sitting": sitting, "level": level,
                    "paper_number": paper_number, "paper_name": paper_name,
                    "has_qp": has_qp, "has_solution": has_solution,
                    "has_comment": has_comment},
    })


@app.get("/question-bank", response_class=HTMLResponse)
def question_bank(
    request: Request, year: str = "", sitting: str = "", level: str = "",
    paper_number: str = "", paper_name: str = "", has_qp: bool = False,
    has_solution: bool = False, has_comment: bool = False, page: int = 1,
    page_size: int = 25,
) -> HTMLResponse:
    return _question_bank_page(
        request, year=year, sitting=sitting, level=level,
        paper_number=paper_number, paper_name=paper_name, has_qp=has_qp,
        has_solution=has_solution, has_comment=has_comment, page=page,
        page_size=page_size,
    )


@app.post("/question-bank/select", response_class=HTMLResponse)
def select_question_bank(request: Request, output_directory: str = Form(default="")) -> HTMLResponse:
    if not output_directory.strip():
        return _question_bank_page(request, message="Enter a collection output directory.")
    try:
        state = question_bank_workflow.select(Path(output_directory))
    except (OSError, ValueError, QuestionBankWorkflowError, UnsafeOutputRootError):
        return _question_bank_page(request, message="The collection output directory is unsafe or unreadable.")
    return _question_bank_page(request, message=f"Collection selected: {state['status']}.")


@app.post("/question-bank/build", response_class=HTMLResponse)
def build_question_bank(request: Request, output_directory: str = Form(default="")) -> HTMLResponse:
    try:
        root = Path(output_directory) if output_directory.strip() else None
        question_bank_workflow.build(root)
    except (OSError, ValueError, QuestionBankWorkflowError, UnsafeOutputRootError) as exc:
        return _question_bank_page(request, message=str(exc))
    return _question_bank_page(request, message="Question Bank build started from the complete local inventory.")


@app.get("/question-bank/exams/{logical_exam_id}", response_class=HTMLResponse)
def question_bank_exam(request: Request, logical_exam_id: str, all_copies: bool = False) -> HTMLResponse:
    service = question_bank_workflow.service()
    if service is None:
        raise HTTPException(status_code=404, detail="Question Bank is not ready.")
    exam = service.find_logical_exam(logical_exam_id)
    if exam is None:
        raise HTTPException(status_code=404, detail="Logical exam was not found.")
    assets = service.assets(logical_exam_id, preferred_only=not all_copies)
    for asset in assets:
        asset["part_label"] = asset.get("component_type", "").replace("_", " ")
    groups = {
        "Question papers": [row for row in assets if row["document_type"] == "QUESTION_PAPER"],
        "Solutions": [row for row in assets if row["document_type"] == "SOLUTION"],
        "Comments": [row for row in assets if row["document_type"] == "COMMENT"],
        "Other material": [row for row in assets if row["document_type"] not in {"QUESTION_PAPER", "SOLUTION", "COMMENT"}],
    }
    return templates.TemplateResponse(request=request, name="question_bank_exam.html", context={
        "exam": exam, "groups": groups, "all_copies": all_copies,
    })


@app.get("/question-bank/review", response_class=HTMLResponse)
def question_bank_review(request: Request) -> HTMLResponse:
    service = question_bank_workflow.service()
    if service is None:
        raise HTTPException(status_code=404, detail="Question Bank is not ready.")
    return templates.TemplateResponse(request=request, name="question_bank_review.html", context={
        "items": service.review_items,
    })


@app.get("/documents/{document_id}")
def question_bank_document(document_id: str) -> FileResponse:
    service = question_bank_workflow.service()
    if service is None:
        raise HTTPException(status_code=404, detail="Question Bank is not ready.")
    try:
        path = service.resolve_local_file(document_id)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Document path is unsafe.") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Document is unavailable.") from exc
    return FileResponse(path, media_type="application/pdf", filename=path.name, content_disposition_type="inline")


@app.get("/api/question-bank/status")
def question_bank_status() -> dict[str, object]:
    return question_bank_workflow.state()
