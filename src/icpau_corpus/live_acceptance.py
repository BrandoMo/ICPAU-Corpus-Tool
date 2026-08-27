"""Tightly bounded, user-confirmed live acceptance over production services."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

from .catalogue import Catalogue, CatalogueRecord, load_catalogue
from .collection_runner import CollectionItemState, CollectionRunner, RetryPolicy
from .downloader import download_file
from .inventory import build_complete_inventory
from .models import CookieHeader
from .paths import validate_output_root
from .planner import CollectionPlan, build_collection_plan
from .url_encoding import normalize_url


MAX_LIVE_ACCEPTANCE_DOWNLOADS = 3


def _default_acceptance_output() -> Path:
    """Return a portable diagnostic output base without developer-machine paths."""
    return Path(tempfile.gettempdir()) / "icpau-corpus-live-acceptance"


def _discover_reference_workspaces() -> tuple[Path, ...]:
    sibling_root = Path(__file__).resolve().parents[2].parent
    protected_names = {"icpau_rag_prep", "icpau_all_downloads"}
    try:
        return tuple(
            path for path in sibling_root.iterdir()
            if path.is_dir() and path.name.casefold() in protected_names
        ) if sibling_root.is_dir() else ()
    except OSError:
        return ()


DEFAULT_REFERENCE_WORKSPACES = _discover_reference_workspaces()


@dataclass(frozen=True, slots=True)
class AcceptanceSample:
    sample_id: str
    purpose: str
    portal_path: str
    source_url: str
    locally_observed_bytes: int
    requires_ampersand_encoding: bool = False

    @property
    def filename(self) -> str:
        return self.portal_path.rsplit("/", 1)[-1]


AUTHORIZED_SAMPLES = (
    AcceptanceSample(
        sample_id="ordinary_small_pdf",
        purpose="Ordinary known-small CPA PDF download and validation",
        portal_path="Students/PAST PAPERS/CPA/2018/June/Integration of Knowledge - Paper 18 - Afternoon-2.pdf",
        source_url=(
            "https://icpauportal.com/online/downloads/d/"
            ".z.Students.z.PAST PAPERS.z.CPA.z.2018.z.June.z."
            "Integration of Knowledge - Paper 18 - Afternoon-2.pdf"
        ),
        locally_observed_bytes=14_197,
    ),
    AcceptanceSample(
        sample_id="ampersand_path_pdf",
        purpose="Known-small CPA PDF exercising single %26 path encoding",
        portal_path=(
            "Students/PAST PAPERS/CPA/2016/November/Papers/"
            "CPA 5 Business Management & Information Systems.pdf"
        ),
        source_url=(
            "https://icpauportal.com/online/downloads/d/"
            ".z.Students.z.PAST PAPERS.z.CPA.z.2016.z.November.z.Papers.z."
            "CPA 5 Business Management & Information Systems.pdf"
        ),
        locally_observed_bytes=25_476,
        requires_ampersand_encoding=True,
    ),
)


class LiveAcceptanceError(RuntimeError):
    """A safe, user-displayable controlled-acceptance failure."""


class InMemoryAuthenticationContext:
    """Holds a validated Cookie header only in the running application process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cookie: CookieHeader | None = None
        self._confirmation_token = ""

    def set_valid(self, cookie: CookieHeader) -> None:
        with self._lock:
            self._cookie = cookie
            self._confirmation_token = secrets.token_urlsafe(32)

    def clear(self) -> None:
        with self._lock:
            self._cookie = None
            self._confirmation_token = ""

    @property
    def is_valid(self) -> bool:
        with self._lock:
            return self._cookie is not None

    @property
    def confirmation_token(self) -> str:
        with self._lock:
            return self._confirmation_token if self._cookie is not None else ""

    def current(self) -> CookieHeader | None:
        with self._lock:
            return self._cookie

    def consume(self, confirmation_token: str) -> CookieHeader | None:
        with self._lock:
            if not self._confirmation_token or not hmac.compare_digest(
                self._confirmation_token,
                confirmation_token,
            ):
                return None
            cookie = self._cookie
            self._cookie = None
            self._confirmation_token = ""
            return cookie


def _catalogue_tree(samples: tuple[AcceptanceSample, ...]) -> list[dict[str, object]]:
    root: list[dict[str, object]] = []
    for sample in samples:
        components = sample.portal_path.split("/")
        nodes = root
        for component in components[:-1]:
            folder = next((node for node in nodes if node.get("text") == component and "href" not in node), None)
            if folder is None:
                folder = {"text": component, "nodes": []}
                nodes.append(folder)
            nodes = folder["nodes"]  # type: ignore[assignment]
        nodes.append({
            "text": components[-1],
            "href": sample.source_url,
            "size_bytes": sample.locally_observed_bytes,
        })
    return root


def _catalogue_bytes(samples: tuple[AcceptanceSample, ...]) -> bytes:
    return (json.dumps(_catalogue_tree(samples), ensure_ascii=True, indent=2) + "\n").encode("utf-8")


def _memory_plan(samples: tuple[AcceptanceSample, ...]) -> CollectionPlan:
    raw = _catalogue_bytes(samples)
    records = tuple(
        CatalogueRecord(
            record_id="acceptance_" + hashlib.sha256(sample.source_url.encode()).hexdigest()[:20],
            source_url=sample.source_url,
            portal_path=sample.portal_path,
            filename=sample.filename,
            extension=".pdf",
            directory_hierarchy=tuple(sample.portal_path.split("/")[:-1]),
            source_metadata={"size_bytes": sample.locally_observed_bytes},
            size_bytes_if_known=sample.locally_observed_bytes,
        )
        for sample in samples
    )
    catalogue = Catalogue(Path("controlled-live-acceptance-memory-only.json"), hashlib.sha256(raw).hexdigest(), records)
    return build_collection_plan(catalogue)


def _atomic_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    with temporary.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def _workspace_signature(root: Path) -> str:
    if not root.exists():
        return "ABSENT"
    digest = hashlib.sha256()
    for path in sorted((item for item in root.rglob("*") if item.is_file()), key=lambda item: str(item).casefold()):
        stat = path.stat()
        relative = path.relative_to(root).as_posix()
        digest.update(f"{relative}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode("utf-8", errors="surrogatepass"))
    return digest.hexdigest()


def _contains_secret(root: Path, cookie: CookieHeader) -> bool:
    candidates = {cookie.value.encode("utf-8")}
    for pair in cookie.value.split(";"):
        _, separator, value = pair.strip().partition("=")
        if separator and value:
            candidates.add(value.encode("utf-8"))
    for path in root.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            if any(candidate and candidate in data for candidate in candidates):
                return True
    return False


class LiveAcceptanceService:
    """Runs exactly the immutable sample set and nothing else."""

    def __init__(
        self,
        *,
        output_base: Path | None = None,
        samples: tuple[AcceptanceSample, ...] = AUTHORIZED_SAMPLES,
        downloader=download_file,
        reference_workspaces: tuple[Path, ...] = DEFAULT_REFERENCE_WORKSPACES,
    ) -> None:
        if not samples or len(samples) > MAX_LIVE_ACCEPTANCE_DOWNLOADS:
            raise ValueError(f"Controlled live acceptance requires 1 to {MAX_LIVE_ACCEPTANCE_DOWNLOADS} samples.")
        if len({sample.sample_id for sample in samples}) != len(samples):
            raise ValueError("Controlled live acceptance sample identifiers must be unique.")
        if not any(sample.requires_ampersand_encoding for sample in samples):
            raise ValueError("Controlled live acceptance requires an ampersand-path sample.")
        self.output_base = validate_output_root(output_base or _default_acceptance_output())
        self.samples = samples
        self.downloader = downloader
        self.reference_workspaces = reference_workspaces
        plan = _memory_plan(samples)
        if not plan.collection_ready or len(plan.included) != len(samples):
            raise ValueError("The controlled live acceptance sample plan is not COLLECTION_READY.")
        self._plan = plan
        for sample in samples:
            normalized = normalize_url(sample.source_url)
            path = urlsplit(normalized).path
            if sample.requires_ampersand_encoding and ("%26" not in path or "%2526" in path or "&" in path):
                raise ValueError("The ampersand acceptance sample does not normalize to one %26 path escape.")

    def preview(self) -> dict[str, object]:
        return {
            "collection_ready": self._plan.collection_ready,
            "authorized_count": len(self.samples),
            "maximum_count": MAX_LIVE_ACCEPTANCE_DOWNLOADS,
            "samples": [
                {
                    "sample_id": sample.sample_id,
                    "purpose": sample.purpose,
                    "portal_path": sample.portal_path,
                    "filename": sample.filename,
                    "locally_observed_bytes": sample.locally_observed_bytes,
                }
                for sample in self.samples
            ],
        }

    def run(self, cookie: CookieHeader) -> dict[str, object]:
        if len(self.samples) > MAX_LIVE_ACCEPTANCE_DOWNLOADS:
            raise LiveAcceptanceError("The controlled acceptance hard limit was exceeded.")
        before = {str(root): _workspace_signature(root) for root in self.reference_workspaces}
        run_id = f"LIVE_ACCEPTANCE_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S_%f')}"
        output_root = validate_output_root(self.output_base / run_id)
        catalogue_path = output_root / "acceptance_catalogue.json"
        _atomic_bytes(catalogue_path, _catalogue_bytes(self.samples))
        plan = build_collection_plan(load_catalogue(catalogue_path))
        if not plan.collection_ready or len(plan.included) != len(self.samples) or plan.review or plan.excluded:
            raise LiveAcceptanceError("The immutable acceptance sample failed the COLLECTION_READY gate.")

        runner = CollectionRunner(self.downloader, retry_policy=RetryPolicy(max_attempts=1))
        run_directory = runner.create_run(plan, output_root, run_id=run_id)
        first_results: list[dict[str, object]] = []
        run = runner.execute(run_directory, cookie, max_items=1)
        attempted_ids: set[str] = set()
        while True:
            for item in run.items:
                if item.attempt_count and item.queue_item_id not in attempted_ids:
                    attempted_ids.add(item.queue_item_id)
                    first_results.append({
                        "sample_id": self._sample_for_path(item.portal_path).sample_id,
                        "portal_path": item.portal_path,
                        "outcome": item.last_outcome,
                        "http_status": item.last_http_status,
                        "bytes": item.size_bytes,
                        "sha256": item.sha256,
                        "validation": item.validation_status,
                    })
            failed = next((item for item in run.items if item.attempt_count and item.state not in {
                CollectionItemState.DOWNLOADED_VALID.value,
                CollectionItemState.EXISTS_VALID.value,
            }), None)
            if failed is not None or len(attempted_ids) == len(self.samples):
                break
            run = runner.resume(run_directory, cookie, plan=plan, max_items=1)

        first_success = len(first_results) == len(self.samples) and all(
            result["outcome"] in {"DOWNLOADED_VALID", "EXISTS_VALID"} for result in first_results
        )
        attempts_before_resume = len(run.attempts)
        resume_results: list[dict[str, object]] = []
        inventory_rows: list[dict[str, object]] = []
        inventory_report: dict[str, object] = {}
        if first_success:
            resumed = runner.resume(run_directory, cookie, plan=plan)
            resume_results = [
                {
                    "sample_id": self._sample_for_path(item.portal_path).sample_id,
                    "outcome": item.last_outcome,
                    "validation": item.validation_status,
                    "bytes": item.size_bytes,
                    "sha256": item.sha256,
                }
                for item in resumed.items
            ]
            if len(resumed.attempts) != attempts_before_resume or any(
                item.state != CollectionItemState.EXISTS_VALID.value for item in resumed.items
            ):
                raise LiveAcceptanceError("The mandatory production resume verification failed.")
            inventory_rows, inventory_report = build_complete_inventory(run_directory)

        after = {str(root): _workspace_signature(root) for root in self.reference_workspaces}
        reference_integrity = before == after
        amp_sample = next(sample for sample in self.samples if sample.requires_ampersand_encoding)
        encoded_path = urlsplit(normalize_url(amp_sample.source_url)).path
        amp_result = next((item for item in first_results if item["sample_id"] == amp_sample.sample_id), None)
        secret_leak = _contains_secret(output_root, cookie)
        state = runner.load_run(run_directory)
        report: dict[str, object] = {
            "label": "LIVE ACCEPTANCE SAMPLE",
            "source_commit": state.git_commit,
            "working_tree_dirty": state.working_tree_dirty,
            "run_id": run_id,
            "authentication_result": "VALID",
            "authorized_sample_count": len(self.samples),
            "attempted_sample_count": len(first_results),
            "samples": first_results,
            "ampersand_live_result": {
                "sample_id": amp_sample.sample_id,
                "encoded_path": encoded_path,
                "contains_single_percent_26": "%26" in encoded_path and "%2526" not in encoded_path and "&" not in encoded_path,
                "download_outcome": amp_result["outcome"] if amp_result else "NOT_ATTEMPTED",
            },
            "resume_results": resume_results,
            "resume_transfer_count": len(state.attempts) - attempts_before_resume,
            "zip_result": "NOT_SELECTED_LOCAL_EVIDENCE_SUPPORTED_TWO_SMALL_PDFS",
            "inventory": inventory_report,
            "inventory_file_count": len(inventory_rows),
            "secret_leak_detected": secret_leak,
            "output_root": str(output_root),
            "run_directory": str(run_directory),
            "reference_workspace_integrity": "UNCHANGED" if reference_integrity else "CHANGED",
            "reference_workspace_signatures_match": reference_integrity,
            "start_collection_enabled": False,
            "full_collection_executed": False,
            "live_acceptance": "VALID" if first_success and not secret_leak and reference_integrity else "INVALID",
        }
        _atomic_bytes(output_root / "live_acceptance_report.json", (json.dumps(report, indent=2, sort_keys=True) + "\n").encode())
        if _contains_secret(output_root, cookie):
            raise LiveAcceptanceError("The secret-leak audit failed; controlled acceptance stopped.")
        return report

    def _sample_for_path(self, portal_path: str) -> AcceptanceSample:
        return next(sample for sample in self.samples if sample.portal_path == portal_path)
