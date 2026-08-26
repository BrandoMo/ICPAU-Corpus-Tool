from icpau_corpus.config import load_acquisition_scope


def test_configuration_loads_cpa_scope() -> None:
    scope = load_acquisition_scope()
    assert scope["qualification"]["include"] == ["CPA"]
    assert scope["qualification"]["exclude"] == ["ATD", "ATC", "CTA"]
    assert scope["unknown"] == {"action": "review", "reason_code": "REVIEW_UNKNOWN_SCOPE"}
