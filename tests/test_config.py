from icpau_corpus.config import load_acquisition_scope


def test_configuration_loads_cpa_scope() -> None:
    assert load_acquisition_scope() == {"qualification": {"include": ["CPA"]}}

