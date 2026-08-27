"""Stable paths for installed package resources and external output."""

from pathlib import Path

from .models import OutputLayout


PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parents[1]
RESOURCE_DIR = PACKAGE_DIR / "resources"
WEB_DIR = RESOURCE_DIR / "web"
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"
CONFIG_DIR = RESOURCE_DIR / "config"
DEFAULT_SCOPE_FILE = CONFIG_DIR / "acquisition_scope.yaml"
EVIDENCE_DIR = RESOURCE_DIR / "evidence"
DEFAULT_ARCHIVE_EVIDENCE_FILE = EVIDENCE_DIR / "archive_scope_analysis.csv"
DEFAULT_NON_DOCUMENT_IMAGE_EVIDENCE_FILE = EVIDENCE_DIR / "non_document_image_evidence.csv"
PROTECTED_WORKSPACE_NAMES = frozenset({
    "icpau_corpus_tool",
    "icpau_rag_prep",
    "icpau_all_downloads",
})


class UnsafeOutputRootError(ValueError):
    """Raised when corpus output would be placed inside the source repository."""


def validate_output_root(root: Path, *, project_root: Path = PROJECT_ROOT) -> Path:
    candidate = Path(root).expanduser().resolve()
    repository = Path(project_root).resolve()
    if candidate == repository or repository in candidate.parents:
        raise UnsafeOutputRootError("Choose an output directory outside this Git repository.")
    protected_components = {part.casefold() for part in candidate.parts}
    if protected_components.intersection(PROTECTED_WORKSPACE_NAMES):
        raise UnsafeOutputRootError("Choose an output directory outside protected ICPAU workspaces.")
    return candidate


def prepare_output_layout(root: Path, *, project_root: Path = PROJECT_ROOT) -> OutputLayout:
    candidate = validate_output_root(root, project_root=project_root)

    corpus = candidate / "corpus"
    metadata = candidate / "_metadata"
    runs = metadata / "runs"
    corpus.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    return OutputLayout(root=candidate, corpus=corpus, metadata=metadata, runs=runs)
