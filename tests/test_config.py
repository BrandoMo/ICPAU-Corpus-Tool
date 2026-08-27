from icpau_corpus.config import load_acquisition_scope


def test_configuration_loads_cpa_scope() -> None:
    scope = load_acquisition_scope()
    assert scope["qualification"]["include"] == ["CPA"]
    assert scope["qualification"]["exclude"] == ["ATD", "ATC", "CTA"]
    assert scope["unknown"] == {"action": "review", "reason_code": "REVIEW_UNKNOWN_SCOPE"}
    assert scope["filename_qualification"]["precedence"] == "after_explicit_hierarchy"
    assert scope["archive_necessity"]["unknown"] == "review"
    assert scope["non_document_image"]["rule_id"] == "EXCLUDE_NON_DOCUMENT_PORTAL_IMAGE"
    assert scope["non_document_image"]["extension_alone_is_sufficient"] is False
    assert scope["collection_execution"]["max_attempts"] == 2
    assert scope["collection_execution"]["auth_failure_action"] == "pause_auth_required"
    assert "HTTP_ERROR" in scope["collection_execution"]["retryable_error_categories"]
    assert scope["archive_extraction"]["recursive_enabled"] is True
    assert scope["archive_extraction"]["unknown_member_action"] == "REVIEW"
