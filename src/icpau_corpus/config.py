"""Read and validate the small, declarative acquisition scope."""

from pathlib import Path
from typing import Any

import yaml

from .paths import DEFAULT_SCOPE_FILE


def load_acquisition_scope(path: Path | None = None) -> dict[str, Any]:
    """Load acquisition scope without adding undocumented filtering rules."""
    scope_path = path or DEFAULT_SCOPE_FILE
    with scope_path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)

    if not isinstance(data, dict):
        raise ValueError("Acquisition scope must be a YAML mapping.")
    qualification = data.get("qualification")
    if not isinstance(qualification, dict) or qualification.get("include") != ["CPA"]:
        raise ValueError("Acquisition scope must currently include only CPA.")
    return data

