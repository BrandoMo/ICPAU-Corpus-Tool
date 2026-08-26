import pytest

from icpau_corpus.catalogue import CatalogueRecord, load_catalogue
from icpau_corpus.paths import PROJECT_ROOT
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
