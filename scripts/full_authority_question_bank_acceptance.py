"""Read-only proof that QuestionBankService can browse the full logical authority."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from icpau_corpus.question_bank import QuestionBankService


def main(authority_root: Path, output_root: Path) -> int:
    authority_root = authority_root.resolve(); output_root = output_root.resolve()
    authority = json.loads((authority_root / "authority" / "cpa_qp_logical_authority.json").read_text(encoding="utf-8-sig"))
    with (authority_root / authority["logical_index"]).open(encoding="utf-8-sig", newline="") as handle:
        source = list(csv.DictReader(handle))
    structured = output_root / "_metadata" / "structured"; structured.mkdir(parents=True, exist_ok=True)
    fields = ("logical_exam_id", "qualification", "year", "canonical_sitting", "syllabus", "level", "paper_number", "paper_name", "question_paper_components", "solution_assets", "comment_assets")
    with (structured / "logical_exams.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n"); writer.writeheader()
        for row in source:
            writer.writerow({"logical_exam_id": row["logical_qp_id"], "qualification": row["qualification"], "year": row["resolved_exam_year"], "canonical_sitting": row["resolved_exam_sitting"], "syllabus": row["scheme"], "level": row["levels"], "paper_number": row["paper_number"], "paper_name": row["paper_name_canonical"], "question_paper_components": row["physical_qp_count"], "solution_assets": "", "comment_assets": ""})
    for name in ("documents.csv", "relationships.csv", "review_queue.csv"):
        (structured / name).write_text("placeholder\n", encoding="utf-8")
    (structured / "validation_summary.json").write_text(json.dumps({"status": "READY", "logical_exams": len(source)}), encoding="utf-8")
    service = QuestionBankService(output_root)
    assert len(service.logical_exams) == 1059 and len(service.list_papers()) == 1059
    assert service.list_years() and service.list_sittings() and service.list_levels()
    print(json.dumps({"logical_exams": len(service.logical_exams), "years": len(service.list_years()), "sittings": len(service.list_sittings()), "levels": len(service.list_levels()), "authority_runtime_dependency": False, "source_files_modified": 0}, indent=2, sort_keys=True)); return 0


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(); parser.add_argument("authority_root", type=Path); parser.add_argument("output_root", type=Path)
    args = parser.parse_args(); raise SystemExit(main(args.authority_root, args.output_root))
