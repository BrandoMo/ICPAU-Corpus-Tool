import icpau_corpus

from icpau_corpus.structured_corpus import SyllabusRegistry


def test_package_imports() -> None:
    assert icpau_corpus.__version__ == "1.0.0"


def test_packaged_syllabus_registry_is_available() -> None:
    assert SyllabusRegistry.default().resolve(2024, 8).paper_name == "Financial Management"
