import csv
import io
import json
import urllib.request
import zipfile
from pathlib import Path

import pytest

from icpau_corpus.archive_extractor import (
    ArchiveExtractor,
    ArchiveSource,
    ExtractionOutcome,
    ExtractionPolicy,
    MemberCoverage,
)
from icpau_corpus.file_validation import sha256_file
from icpau_corpus.inventory import build_complete_inventory


PDF = b"%PDF-1.4\nfixture\n%%EOF\n"


def zip_bytes(members):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return output.getvalue()


def setup_archive(tmp_path, members, name="mixed.zip"):
    output = tmp_path / "output"
    run = output / "_metadata" / "runs" / "RUN_TEST"
    run.mkdir(parents=True)
    archive = output / "corpus" / "Students" / "SOLUTIONS" / name
    archive.parent.mkdir(parents=True)
    archive.write_bytes(zip_bytes(members))
    source = ArchiveSource(
        "RUN_TEST", "rec_archive", "https://icpauportal.com/generated/mixed.zip",
        archive.relative_to(output).as_posix(), material_category="solutions",
    )
    return output, run, archive, source


def outcomes(rows):
    return {row["member_path"]: row for row in rows if row["member_path"]}


def test_mixed_required_archive_retained_and_member_scoped(tmp_path) -> None:
    output, run, archive, source = setup_archive(tmp_path, {
        "CPA/qp.pdf": PDF,
        "ATD/excluded.pdf": PDF,
        "ATC/excluded.pdf": PDF,
        "CTA/excluded.pdf": PDF,
        "unknown/ambiguous.bin": b"?",
    })
    before = archive.read_bytes()
    rows = ArchiveExtractor().extract(run, [source])
    by_member = outcomes(rows)
    assert by_member["CPA/qp.pdf"]["extraction_outcome"] == "EXTRACTED_VALID"
    assert by_member["ATD/excluded.pdf"]["extraction_outcome"] == "SKIPPED_NON_TARGET"
    assert by_member["ATC/excluded.pdf"]["extraction_outcome"] == "SKIPPED_NON_TARGET"
    assert by_member["CTA/excluded.pdf"]["extraction_outcome"] == "SKIPPED_NON_TARGET"
    assert by_member["unknown/ambiguous.bin"]["extraction_outcome"] == "REVIEW_REQUIRED"
    assert archive.read_bytes() == before
    assert (output / by_member["CPA/qp.pdf"]["local_relative_path"]).is_file()
    assert not list(output.rglob("excluded.pdf"))


def test_required_generic_archive_does_not_inherit_target_scope_to_every_member(tmp_path) -> None:
    _, run, _, source = setup_archive(tmp_path, {"CPA/solution.pdf": PDF, "ATD/no.pdf": PDF})
    rows = ArchiveExtractor().extract(run, [source])
    assert {row["qualification"] for row in rows} == {"CPA", "ATD"}


def test_member_coverage_metadata_does_not_suppress_target_extraction(tmp_path) -> None:
    output, run, _, source = setup_archive(tmp_path, {"CPA/direct.pdf": PDF, "CPA/only.pdf": PDF})
    rows = ArchiveExtractor(coverage={
        "CPA/direct.pdf": MemberCoverage.DIRECTLY_AVAILABLE.value,
        "CPA/only.pdf": MemberCoverage.ARCHIVE_ONLY.value,
    }).extract(run, [source])
    by_member = outcomes(rows)
    assert by_member["CPA/direct.pdf"]["coverage_status"] == "DIRECTLY_AVAILABLE"
    assert by_member["CPA/only.pdf"]["coverage_status"] == "ARCHIVE_ONLY"
    assert all((output / row["local_relative_path"]).exists() for row in by_member.values())


def test_two_level_nested_archive_recursion_and_provenance(tmp_path) -> None:
    deepest = zip_bytes({"CPA/nested_solution.pdf": PDF})
    middle = zip_bytes({"CPA/deep.zip": deepest, "ATD/no.pdf": PDF})
    output, run, _, source = setup_archive(tmp_path, {"nested.zip": middle})
    rows = ArchiveExtractor().extract(run, [source])
    leaf = next(row for row in rows if row["member_path"] == "CPA/nested_solution.pdf")
    assert leaf["nested_depth"] == 2
    assert leaf["parent_archive_sha256"]
    assert leaf["archive_sha256"] != leaf["parent_archive_sha256"]
    assert leaf["source_url"] == source.source_url
    assert leaf["source_catalogue_record_id"] == source.catalogue_record_id
    assert (output / leaf["local_relative_path"]).read_bytes() == PDF
    assert sum(row["extraction_outcome"] == "NESTED_ARCHIVE_EXTRACTED" for row in rows) == 2


def test_identical_nested_bytes_in_sibling_paths_preserve_each_relationship(tmp_path) -> None:
    nested = zip_bytes({"CPA/file.pdf": PDF})
    output, run, _, source = setup_archive(tmp_path, {"CPA/a.zip": nested, "CPA/b.zip": nested})
    rows = ArchiveExtractor().extract(run, [source])
    leaves = [row for row in rows if row["member_path"] == "CPA/file.pdf"]
    assert len(leaves) == 2
    assert {row["archive_member_chain"] for row in leaves} == {"CPA/a.zip", "CPA/b.zip"}
    assert len({row["local_relative_path"] for row in leaves}) == 2
    assert all((output / row["local_relative_path"]).is_file() for row in leaves)


@pytest.mark.parametrize("member", ["../../escape.pdf", "/absolute.pdf", "C:/drive.pdf", "..\\escape.pdf"])
def test_zip_slip_and_absolute_paths_are_rejected(tmp_path, member) -> None:
    output, run, _, source = setup_archive(tmp_path, {member: PDF})
    rows = ArchiveExtractor().extract(run, [source])
    assert rows[0]["extraction_outcome"] == "UNSAFE_MEMBER_PATH"
    assert not (tmp_path / "escape.pdf").exists()
    assert not list(output.rglob("absolute.pdf"))


def test_recursion_depth_limit_is_structured(tmp_path) -> None:
    level2 = zip_bytes({"CPA/file.pdf": PDF})
    level1 = zip_bytes({"CPA/level2.zip": level2})
    _, run, _, source = setup_archive(tmp_path, {"CPA/level1.zip": level1})
    rows = ArchiveExtractor(policy=ExtractionPolicy(maximum_nested_depth=1)).extract(run, [source])
    assert any(row["extraction_outcome"] == "SAFETY_LIMIT_EXCEEDED" and row["error_category"] == "MAXIMUM_NESTED_DEPTH" for row in rows)


def test_size_and_compression_limits_are_structured_without_large_fixture(tmp_path) -> None:
    _, run, _, source = setup_archive(tmp_path, {"CPA/file.pdf": PDF})
    rows = ArchiveExtractor(policy=ExtractionPolicy(maximum_extracted_bytes=4)).extract(run, [source])
    assert rows[0]["error_category"] == "MAXIMUM_EXTRACTED_BYTES"
    output2, run2, _, source2 = setup_archive(tmp_path / "ratio", {"CPA/repeated.bin": b"0" * 1000})
    rows2 = ArchiveExtractor(policy=ExtractionPolicy(maximum_compression_ratio=2)).extract(run2, [source2])
    assert rows2[0]["error_category"] == "COMPRESSION_RATIO"


def test_member_count_limit_is_structured(tmp_path) -> None:
    _, run, _, source = setup_archive(tmp_path, {"CPA/one.pdf": PDF, "CPA/two.pdf": PDF})
    rows = ArchiveExtractor(policy=ExtractionPolicy(maximum_member_count=1)).extract(run, [source])
    assert rows[0]["extraction_outcome"] == "EXTRACTED_VALID"
    assert rows[1]["extraction_outcome"] == "SAFETY_LIMIT_EXCEEDED"
    assert rows[1]["error_category"] == "MAXIMUM_MEMBER_COUNT"


def test_case_and_sanitization_collisions_never_overwrite(tmp_path) -> None:
    output, run, _, source = setup_archive(tmp_path, {"CPA/Report?.pdf": PDF, "CPA/report*.pdf": PDF + b"x"})
    rows = ArchiveExtractor().extract(run, [source])
    paths = [row["local_relative_path"] for row in rows]
    assert len({path.casefold() for path in paths}) == 2
    assert any("__" in PurePathName(path) for path in paths)
    assert [len((output / path).read_bytes()) for path in paths] == [len(PDF), len(PDF) + 1]


def test_duplicate_member_names_are_distinct_and_never_overwrite(tmp_path) -> None:
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("CPA/same.pdf", PDF)
        with pytest.warns(UserWarning, match="Duplicate name"):
            archive.writestr("CPA/same.pdf", PDF + b"second")
    output, run, archive_path, source = setup_archive(tmp_path, {"placeholder": b"x"})
    archive_path.write_bytes(payload.getvalue())
    rows = ArchiveExtractor().extract(run, [source])
    assert len(rows) == 2
    assert len({row["member_header_offset"] for row in rows}) == 2
    assert len({row["local_relative_path"].casefold() for row in rows}) == 2
    assert sorted(len((output / row["local_relative_path"]).read_bytes()) for row in rows) == sorted((len(PDF), len(PDF) + 6))


def PurePathName(path):
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def test_interrupted_extraction_resumes_without_rewriting_valid_members(tmp_path) -> None:
    nested = zip_bytes({"CPA/nested.pdf": PDF})
    output, run, _, source = setup_archive(tmp_path, {"CPA/one.pdf": PDF, "CPA/two.pdf": PDF, "CPA/nested.zip": nested})
    first = ArchiveExtractor().extract(run, [source], max_new_members=2)
    extracted = [row for row in first if row["extraction_outcome"] == "EXTRACTED_VALID"]
    first_path = output / extracted[0]["local_relative_path"]
    mtime = first_path.stat().st_mtime_ns
    final = ArchiveExtractor().extract(run, [source])
    assert first_path.stat().st_mtime_ns == mtime
    assert any(row["extraction_outcome"] == "EXISTS_VALID" for row in final)
    assert json.loads((run / "extraction_state.json").read_text())["state"] == "COMPLETED"
    assert any(row["member_path"] == "CPA/nested.pdf" for row in final)


def test_invalid_existing_extraction_is_replaced_safely(tmp_path) -> None:
    output, run, _, source = setup_archive(tmp_path, {"CPA/file.pdf": PDF})
    first = ArchiveExtractor().extract(run, [source])
    path = output / first[0]["local_relative_path"]
    path.write_bytes(b"corrupt")
    second = ArchiveExtractor().extract(run, [source])
    assert path.read_bytes() == PDF
    assert second[0]["extraction_outcome"] == "EXTRACTED_VALID"


def test_excluded_archive_is_not_eligible(tmp_path) -> None:
    _, run, _, source = setup_archive(tmp_path, {"CPA/file.pdf": PDF})
    excluded = ArchiveSource(**{**source.__dict__, "scope_decision": "EXCLUDE"}) if hasattr(source, "__dict__") else ArchiveSource(source.run_id, source.catalogue_record_id, source.source_url, source.archive_relative_path, scope_decision="EXCLUDE")
    with pytest.raises(ValueError, match="INCLUDE"):
        ArchiveExtractor().extract(run, [excluded])


def test_complete_inventory_includes_downloaded_and_extracted_with_lineage(tmp_path) -> None:
    output, run, archive, source = setup_archive(tmp_path, {"CPA/file.pdf": PDF})
    direct = output / "corpus" / "Students" / "PAST PAPERS" / "CPA" / "direct.doc"
    direct.parent.mkdir(parents=True)
    direct.write_bytes(b"doc")
    ArchiveExtractor().extract(run, [source])
    state = {
        "run_id": "RUN_TEST", "state": "COMPLETED", "catalogue_reference_count": 3, "included_reference_count": 2,
        "items": [
            {"state": "DOWNLOADED_VALID", "destination_relative_path": archive.relative_to(output).as_posix(), "source_url": source.source_url, "record_id": source.catalogue_record_id, "qualification": "", "material_category": "solutions"},
            {"state": "DOWNLOADED_VALID", "destination_relative_path": direct.relative_to(output).as_posix(), "source_url": "https://icpauportal.com/direct.doc", "record_id": "rec_direct", "qualification": "CPA", "material_category": "question_papers"},
        ],
    }
    (run / "collection_state.json").write_text(json.dumps(state), encoding="utf-8")
    inventory, report = build_complete_inventory(run)
    assert {row["origin"] for row in inventory} == {"DOWNLOADED_SOURCE", "EXTRACTED_MEMBER"}
    extracted = next(row for row in inventory if row["origin"] == "EXTRACTED_MEMBER")
    assert extracted["source_url"] == source.source_url
    assert extracted["parent_archive_relative_path"] == source.archive_relative_path
    assert extracted["archive_member_chain"] == ""
    assert extracted["archive_member_path"] == "CPA/file.pdf"
    assert report["catalogue_references"] == 3
    assert report["unique_planned_downloads"] == 2
    assert report["complete_physical_collection_files"] == 3
    assert report["unique_planned_downloads"] != report["complete_physical_collection_files"]
    assert report["archives_retained"] == report["archives_processed"] == 1
    assert (output / "_metadata" / "complete_file_inventory_latest.csv").is_file()
    text = (run / "complete_collection_report.txt").read_text()
    assert "distinct counts" in text


def test_complete_inventory_rejects_unfinished_collection(tmp_path) -> None:
    _, run, _, _ = setup_archive(tmp_path, {"CPA/file.pdf": PDF})
    (run / "collection_state.json").write_text(json.dumps({"run_id": "RUN_TEST", "state": "RUNNING", "items": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="finished collection"):
        build_complete_inventory(run)


def test_extraction_uses_no_network(monkeypatch, tmp_path) -> None:
    calls = 0
    def forbidden(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise AssertionError("network forbidden")
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)
    _, run, _, source = setup_archive(tmp_path, {"CPA/file.pdf": PDF})
    ArchiveExtractor().extract(run, [source])
    assert calls == 0
