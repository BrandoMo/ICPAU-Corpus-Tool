"""FastAPI application for the local ICPAU Corpus Tool interface."""

from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .authentication import AuthenticationService, CookieFormatError, build_ui_cookie_header
from .catalogue import CatalogueFormatError, load_catalogue
from .config import load_acquisition_scope
from .live_acceptance import InMemoryAuthenticationContext, LiveAcceptanceError, LiveAcceptanceService
from .models import AuthenticationResult, AuthenticationStatus
from .paths import STATIC_DIR, TEMPLATES_DIR, UnsafeOutputRootError
from .planner import build_collection_plan, write_plan_artifacts


app = FastAPI(title="ICPAU Corpus Tool", version="0.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATES_DIR)
authentication_service = AuthenticationService()
authentication_context = InMemoryAuthenticationContext()
live_acceptance_service = LiveAcceptanceService()


def _page(
    request: Request,
    message: str | None = None,
    output_directory: str = "",
    catalogue_file: str = "",
    authentication: AuthenticationResult | None = None,
    plan_summary: dict[str, object] | None = None,
    plan_run_directory: str = "",
    acceptance_result: dict[str, object] | None = None,
) -> HTMLResponse:
    scope = load_acquisition_scope()
    acceptance_plan = live_acceptance_service.preview() if authentication_context.is_valid else None
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "scope": ", ".join(scope["qualification"]["include"]),
            "message": message,
            "output_directory": output_directory,
            "catalogue_file": catalogue_file,
            "authentication": authentication,
            "plan_summary": plan_summary,
            "plan_run_directory": plan_run_directory,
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
    return _page(request, result.message, output_directory, authentication=result)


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
    except UnsafeOutputRootError:
        return _page(
            request,
            "Choose an output directory outside this repository. No preview was run.",
            output_directory,
            catalogue_file,
        )
    except (OSError, CatalogueFormatError, ValueError):
        return _page(
            request,
            "The local catalogue could not be read or planned. No network request was made.",
            output_directory,
            catalogue_file,
        )
    return _page(
        request,
        "Offline collection plan created. NO FILES HAVE BEEN DOWNLOADED.",
        output_directory,
        catalogue_file,
        plan_summary=plan.summary(),
        plan_run_directory=str(artifacts.run_directory),
    )
