"""Stable paths for repository-managed application resources."""

from pathlib import Path


PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parents[1]
WEB_DIR = PROJECT_ROOT / "web"
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"
CONFIG_DIR = PROJECT_ROOT / "config"
DEFAULT_SCOPE_FILE = CONFIG_DIR / "acquisition_scope.yaml"

