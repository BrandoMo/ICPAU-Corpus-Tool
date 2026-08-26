from icpau_corpus.config import load_acquisition_scope


def test_configuration_loads_cpa_scope() -> None:
    scope = load_acquisition_scope()
    assert scope["qualification"] == {"include": ["CPA"]}
    assert scope["future_pass_3_policy"]["explicit_non_cpa_exclusions"] == ["ATD", "ATC", "CTA"]
