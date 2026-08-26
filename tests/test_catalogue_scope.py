import pytest

from pathlib import Path

from icpau_corpus.catalogue import Catalogue, CatalogueRecord, load_catalogue
from icpau_corpus.paths import PROJECT_ROOT
from icpau_corpus.planner import build_collection_plan
from icpau_corpus.scope import ScopeClassifier, ScopeDecisionValue


FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "catalogue_pass3.json"


def decisions_by_filename():
    catalogue = load_catalogue(FIXTURE)
    classifier = ScopeClassifier()
    return {record.filename: classifier.classify(record) for record in catalogue.records}


def test_catalogue_model_preserves_structure_and_metadata() -> None:
    catalogue = load_catalogue(FIXTURE)
    assert len(catalogue.records) == 10
    record = next(item for item in catalogue.records if item.filename == "Generated CPA Question Paper.pdf")
    assert record.directory_hierarchy == ("Students", "PAST PAPERS", "CPA")
    assert record.portal_path == "Students/PAST PAPERS/CPA/Generated CPA Question Paper.pdf"
    assert record.extension == ".pdf"
    assert record.size_bytes_if_known == 1234
    assert record.source_metadata["color"] == "fixture"
    assert len({item.record_id for item in catalogue.records}) == 10


def test_known_cpa_materials_are_included() -> None:
    decisions = decisions_by_filename()
    assert decisions["Generated CPA Question Paper.pdf"].reason_code == "INCLUDE_CPA_QUESTION_PAPERS"
    assert decisions["Generated CPA Solution.pdf"].reason_code == "INCLUDE_CPA_SOLUTIONS"
    assert decisions["Generated Examiner's Comments & Report.pdf"].reason_code == "INCLUDE_CPA_COMMENTS"
    model = decisions["Generated CPA Model Material.pdf"]
    assert model.decision is ScopeDecisionValue.INCLUDE
    assert model.reason_code == "INCLUDE_CPA_MODEL_MATERIAL"
    assert model.material_category == "model_material"


def test_explicit_non_cpa_qualifications_are_excluded() -> None:
    decisions = decisions_by_filename()
    assert decisions["Generated ATD Paper.pdf"].reason_code == "EXCLUDE_QUALIFICATION_ATD"
    assert decisions["Generated ATC Solution.pdf"].reason_code == "EXCLUDE_QUALIFICATION_ATC"
    assert decisions["Generated CTA Paper.pdf"].reason_code == "EXCLUDE_QUALIFICATION_CTA"


def test_known_heavy_category_is_excluded() -> None:
    decision = decisions_by_filename()["Generated Webinar Archive.zip"]
    assert decision.decision is ScopeDecisionValue.EXCLUDE
    assert decision.reason_code == "EXCLUDE_CATEGORY_STUDENT_ENGAGEMENT_WEBINARS"


@pytest.mark.parametrize(
    ("branch", "reason"),
    [
        ("ENGAGEMENT SEMINAR", "EXCLUDE_CATEGORY_ENGAGEMENT_SEMINAR"),
        ("seminar_presentations", "EXCLUDE_CATEGORY_SEMINAR_PRESENTATIONS"),
    ],
)
def test_historical_category_rules(branch, reason) -> None:
    record = CatalogueRecord(
        record_id="generated",
        source_url="https://icpauportal.com/online/downloads/generated/archive.zip",
        portal_path=f"Students/{branch}/Generated Archive.zip",
        filename="Generated Archive.zip",
        extension=".zip",
        directory_hierarchy=("Students", branch),
        source_metadata={},
    )
    decision = ScopeClassifier().classify(record)
    assert decision.decision is ScopeDecisionValue.EXCLUDE
    assert decision.reason_code == reason


def test_unknown_path_requires_review() -> None:
    decision = decisions_by_filename()["Generated Unknown Item.pdf"]
    assert decision.decision is ScopeDecisionValue.REVIEW
    assert decision.reason_code == "REVIEW_UNKNOWN_SCOPE"


def generic_record(
    filename: str,
    *,
    hierarchy=("Students", "COMMENTS"),
    record_id: str | None = None,
) -> CatalogueRecord:
    return CatalogueRecord(
        record_id=record_id or f"generated-{filename}",
        source_url=f"https://icpauportal.com/online/downloads/generated/{filename}",
        portal_path="/".join((*hierarchy, filename)),
        filename=filename,
        extension=Path(filename).suffix.lower(),
        directory_hierarchy=hierarchy,
        source_metadata={},
    )


@pytest.mark.parametrize(
    ("filename", "decision", "qualification", "rule_id"),
    [
        ("CPA Reports June 2017.pdf", ScopeDecisionValue.INCLUDE, "CPA", "EXPLICIT_FILENAME_QUALIFICATION_CPA"),
        ("ATD Examiners Reports.pdf", ScopeDecisionValue.EXCLUDE, "ATD", "EXPLICIT_FILENAME_QUALIFICATION_ATD"),
        ("CTA June 2017 reports.pdf", ScopeDecisionValue.EXCLUDE, "CTA", "EXPLICIT_FILENAME_QUALIFICATION_CTA"),
    ],
)
def test_anchored_filename_qualification(filename, decision, qualification, rule_id) -> None:
    result = ScopeClassifier(archive_evidence={}).classify(generic_record(filename))
    assert result.decision is decision
    assert result.qualification == qualification
    assert result.matched_rule_id == rule_id


@pytest.mark.parametrize("filename", ["SCPart Schedule.pdf", "ATDecision.pdf", "CTAudit Notes.pdf", "Report CPA 2020.pdf"])
def test_embedded_or_unanchored_qualification_letters_do_not_classify(filename) -> None:
    result = ScopeClassifier(archive_evidence={}).classify(generic_record(filename))
    assert result.decision is ScopeDecisionValue.REVIEW


def test_explicit_hierarchy_qualification_precedes_filename_qualification() -> None:
    result = ScopeClassifier(archive_evidence={}).classify(
        generic_record("ATD misleading label.pdf", hierarchy=("Students", "COMMENTS", "CPA"))
    )
    assert result.decision is ScopeDecisionValue.INCLUDE
    assert result.qualification == "CPA"
    assert result.matched_rule_id == "INCLUDE_CPA_COMMENTS"


def test_confirmed_non_document_portal_image_is_excluded() -> None:
    record = generic_record(
        "142550.jpg",
        hierarchy=("Students", "PAST PAPERS"),
        record_id="rec_e7309ee8d4316fd75c8b",
    )
    result = ScopeClassifier().classify(record)
    assert result.decision is ScopeDecisionValue.EXCLUDE
    assert result.reason_code == "EXCLUDE_NON_DOCUMENT_PORTAL_IMAGE"


@pytest.mark.parametrize("filename", ["Unresolved Scan.jpg", "Unresolved Scan.jpeg"])
def test_image_extension_alone_is_not_sufficient_for_exclusion(filename) -> None:
    result = ScopeClassifier(archive_evidence={}, non_document_image_evidence={}).classify(
        generic_record(filename, hierarchy=("Students", "PAST PAPERS"))
    )
    assert result.decision is ScopeDecisionValue.REVIEW
    assert result.reason_code == "REVIEW_UNKNOWN_SCOPE"


def test_ambiguous_image_remains_review() -> None:
    result = ScopeClassifier().classify(
        generic_record("Potential Study Diagram.jpg", hierarchy=("Students", "PAST PAPERS"))
    )
    assert result.decision is ScopeDecisionValue.REVIEW


def test_legitimate_image_like_target_evidence_is_not_excluded() -> None:
    result = ScopeClassifier().classify(
        generic_record("Study Diagram.jpg", hierarchy=("Students", "PAST PAPERS", "CPA"))
    )
    assert result.decision is ScopeDecisionValue.INCLUDE
    assert result.reason_code == "INCLUDE_CPA_QUESTION_PAPERS"


def test_resolved_historical_image_allows_zero_review_and_ready() -> None:
    record = generic_record(
        "142550.jpg",
        hierarchy=("Students", "PAST PAPERS"),
        record_id="rec_e7309ee8d4316fd75c8b",
    )
    plan = build_collection_plan(Catalogue(Path("historical-image.json"), "fixture", (record,)))
    assert len(plan.review) == 0
    assert plan.collection_ready is True
