"""Stable paths for repository-managed application resources."""

from pathlib import Path

from .models import OutputLayout


PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parents[1]
WEB_DIR = PROJECT_ROOT / "web"
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"
CONFIG_DIR = PROJECT_ROOT / "config"
DEFAULT_SCOPE_FILE = CONFIG_DIR / "acquisition_scope.yaml"
DEFAULT_ARCHIVE_EVIDENCE_FILE = PROJECT_ROOT / "reports" / "archive_scope_analysis.csv"
DEFAULT_NON_DOCUMENT_IMAGE_EVIDENCE_FILE = PROJECT_ROOT / "reports" / "non_document_image_evidence.csv"


class UnsafeOutputRootError(ValueError):
    """Raised when corpus output would be placed inside the source repository."""


def validate_output_root(root: Path, *, project_root: Path = PROJECT_ROOT) -> Path:
    candidate = Path(root).expanduser().resolve()
    repository = Path(project_root).resolve()
    if candidate == repository or repository in candidate.parents:
        raise UnsafeOutputRootError("Choose an output directory outside this Git repository.")
    return candidate


def prepare_output_layout(root: Path, *, project_root: Path = PROJECT_ROOT) -> OutputLayout:
    candidate = validate_output_root(root, project_root=project_root)

    corpus = candidate / "corpus"
    metadata = candidate / "_metadata"
    runs = metadata / "runs"
    corpus.mkdir(parents=True, exist_ok=True)
    runs.mkdir(parents=True, exist_ok=True)
    return OutputLayout(root=candidate, corpus=corpus, metadata=metadata, runs=runs)
