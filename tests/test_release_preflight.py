import io
import tarfile
import zipfile
from pathlib import Path

from icpau_corpus.package_audit import inspect_sdist, inspect_wheel
from icpau_corpus.paths import (
    DEFAULT_ARCHIVE_EVIDENCE_FILE,
    DEFAULT_NON_DOCUMENT_IMAGE_EVIDENCE_FILE,
    DEFAULT_SCOPE_FILE,
    PROJECT_ROOT,
    STATIC_DIR,
    TEMPLATES_DIR,
)


def test_runtime_resources_are_package_local_and_synchronized() -> None:
    assert DEFAULT_SCOPE_FILE.is_relative_to(Path(__file__).parents[1] / "src" / "icpau_corpus")
    pairs = (
        (PROJECT_ROOT / "config" / "acquisition_scope.yaml", DEFAULT_SCOPE_FILE),
        (PROJECT_ROOT / "reports" / "archive_scope_analysis.csv", DEFAULT_ARCHIVE_EVIDENCE_FILE),
        (PROJECT_ROOT / "reports" / "non_document_image_evidence.csv", DEFAULT_NON_DOCUMENT_IMAGE_EVIDENCE_FILE),
        (PROJECT_ROOT / "web" / "templates" / "index.html", TEMPLATES_DIR / "index.html"),
        (PROJECT_ROOT / "web" / "templates" / "question_bank.html", TEMPLATES_DIR / "question_bank.html"),
        (PROJECT_ROOT / "web" / "templates" / "question_bank_exam.html", TEMPLATES_DIR / "question_bank_exam.html"),
        (PROJECT_ROOT / "web" / "templates" / "question_bank_review.html", TEMPLATES_DIR / "question_bank_review.html"),
        (PROJECT_ROOT / "web" / "static" / "styles.css", STATIC_DIR / "styles.css"),
        (PROJECT_ROOT / "web" / "static" / "cookies.js", STATIC_DIR / "cookies.js"),
    )
    for repository_copy, packaged_copy in pairs:
        assert repository_copy.read_bytes() == packaged_copy.read_bytes()


def test_wheel_audit_accepts_runtime_files_and_rejects_prohibited_payload(tmp_path) -> None:
    safe = tmp_path / "safe.whl"
    with zipfile.ZipFile(safe, "w") as archive:
        archive.writestr("icpau_corpus/__init__.py", "__version__ = 'test'\n")
        archive.writestr("icpau_corpus/resources/config/scope.yaml", "policy_version: 1\n")
    assert inspect_wheel(safe)["passed"] is True

    unsafe = tmp_path / "unsafe.whl"
    with zipfile.ZipFile(unsafe, "w") as archive:
        archive.writestr("icpau_corpus/corpus/real.pdf", b"%PDF-not-allowed")
        archive.writestr("icpau_corpus/settings.txt", r"D:\PROJECT_FILES\SMART_BANK")
    result = inspect_wheel(unsafe)
    assert result["passed"] is False
    assert {item["reason"] for item in result["prohibited_package_payloads"]} == {
        "PROHIBITED_SUFFIX", "DEVELOPER_PATH_OR_USERNAME",
    }


def test_sdist_audit_accepts_source_and_rejects_corpus_payload(tmp_path) -> None:
    safe = tmp_path / "safe.tar.gz"
    with tarfile.open(safe, "w:gz") as archive:
        data = b"version = '1.0.0'\n"
        info = tarfile.TarInfo("project/pyproject.toml"); info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    assert inspect_sdist(safe)["passed"] is True

    unsafe = tmp_path / "unsafe.tar.gz"
    with tarfile.open(unsafe, "w:gz") as archive:
        data = b"%PDF-generated"
        info = tarfile.TarInfo("project/corpus/document.pdf"); info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
    result = inspect_sdist(unsafe)
    assert result["passed"] is False
    assert result["prohibited_package_payloads"][0]["reason"] == "PROHIBITED_SUFFIX"
