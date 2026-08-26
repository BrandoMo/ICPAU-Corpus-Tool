"""Offline parser for the historical ICPAU directory-tree catalogue format."""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class CatalogueRecord:
    record_id: str
    source_url: str
    portal_path: str
    filename: str
    extension: str
    directory_hierarchy: tuple[str, ...]
    source_metadata: dict[str, Any]
    size_bytes_if_known: int | None = None


@dataclass(frozen=True, slots=True)
class Catalogue:
    source_path: Path
    source_sha256: str
    records: tuple[CatalogueRecord, ...]


class CatalogueFormatError(ValueError):
    pass


def _known_size(node: dict[str, Any]) -> int | None:
    for key in ("size_bytes", "size", "file_size", "content_length", "length"):
        value = node.get(key)
        if isinstance(value, int) and value >= 0:
            return value
        if isinstance(value, str):
            compact = value.strip().replace(",", "")
            if compact.isdigit():
                return int(compact)
    return None


def _stable_record_id(path: tuple[str, ...], filename: str, url: str, occurrence: int) -> str:
    identity = "\x1f".join((*path, filename, url, str(occurrence)))
    return "rec_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]


def load_catalogue(path: Path) -> Catalogue:
    source_path = Path(path).expanduser().resolve()
    raw = source_path.read_bytes()
    try:
        tree = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CatalogueFormatError("The catalogue is not valid UTF-8 JSON.") from exc
    if not isinstance(tree, list):
        raise CatalogueFormatError("The catalogue root must be a list of tree nodes.")

    records: list[CatalogueRecord] = []
    occurrences: Counter[tuple[tuple[str, ...], str, str]] = Counter()

    def walk(nodes: object, hierarchy: tuple[str, ...]) -> None:
        if not isinstance(nodes, list):
            raise CatalogueFormatError("Every catalogue nodes field must be a list.")
        for node in nodes:
            if not isinstance(node, dict):
                raise CatalogueFormatError("Every catalogue node must be an object.")
            name = re.sub(r"\s+", " ", str(node.get("text", ""))).strip()
            href_value = node.get("href")
            if href_value is not None and str(href_value).strip():
                source_url = str(href_value).strip()
                filename = name or Path(urllib.parse.urlsplit(source_url).path).name
                if not filename:
                    raise CatalogueFormatError("A catalogue file reference has no filename.")
                fingerprint = (hierarchy, filename, source_url)
                occurrence = occurrences[fingerprint]
                occurrences[fingerprint] += 1
                metadata = {
                    key: value
                    for key, value in node.items()
                    if key not in {"text", "href", "nodes"}
                }
                records.append(
                    CatalogueRecord(
                        record_id=_stable_record_id(hierarchy, filename, source_url, occurrence),
                        source_url=source_url,
                        portal_path="/".join((*hierarchy, filename)),
                        filename=filename,
                        extension=Path(urllib.parse.urlsplit(source_url).path).suffix.lower(),
                        directory_hierarchy=hierarchy,
                        source_metadata=metadata,
                        size_bytes_if_known=_known_size(node),
                    )
                )
            children = node.get("nodes") or []
            if children:
                walk(children, hierarchy + (name or "_unnamed_folder_",))

    walk(tree, ())
    if not records:
        raise CatalogueFormatError("The catalogue contains no href file references.")
    return Catalogue(
        source_path=source_path,
        source_sha256=hashlib.sha256(raw).hexdigest(),
        records=tuple(records),
    )

