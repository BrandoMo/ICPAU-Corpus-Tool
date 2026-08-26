"""FastAPI application for the local ICPAU Corpus Tool interface."""

from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import load_acquisition_scope
from .paths import STATIC_DIR, TEMPLATES_DIR


app = FastAPI(title="ICPAU Corpus Tool", version="0.1.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATES_DIR)


def _page(request: Request, message: str | None = None, output_directory: str = "") -> HTMLResponse:
    scope = load_acquisition_scope()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "scope": ", ".join(scope["qualification"]["include"]),
            "message": message,
            "output_directory": output_directory,
        },
    )


@app.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    return _page(request)


@app.post("/validate-cookie", response_class=HTMLResponse)
def validate_cookie_placeholder(
    request: Request,
    session_cookie: str = Form(default=""),
    output_directory: str = Form(default=""),
) -> HTMLResponse:
    # Intentionally do not log, persist, echo, or otherwise use session_cookie.
    del session_cookie
    return _page(
        request,
        "Placeholder only: cookie validation is not implemented in Pass 1.",
        output_directory,
    )


@app.post("/preview", response_class=HTMLResponse)
def preview_placeholder(
    request: Request,
    session_cookie: str = Form(default=""),
    output_directory: str = Form(default=""),
) -> HTMLResponse:
    # Intentionally do not log, persist, echo, or otherwise use session_cookie.
    del session_cookie
    if output_directory:
        candidate = Path(output_directory).expanduser()
        if candidate.resolve() == Path.cwd().resolve() or Path.cwd().resolve() in candidate.resolve().parents:
            message = "Choose an output directory outside this repository. No preview was run."
        else:
            message = "Placeholder only: collection preview is not implemented in Pass 1."
    else:
        message = "Enter an external output directory. Collection preview is not implemented in Pass 1."
    return _page(request, message, output_directory)

