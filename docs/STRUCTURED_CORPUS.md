# Structured Corpus Foundation

## Boundary and pipeline

The acquisition inventory answers which physical files exist and where they came from. The structured layer answers what each document means and how it relates to an examination. Its input is the established `complete_file_inventory.csv`; it never renames, rewrites, moves, or deletes a source file.

```text
CollectionRunner
  -> ArchiveExtractor
  -> Complete Physical Inventory
  -> StructuredCorpusBuilder
  -> portable question-bank exports
```

Automatic construction after collection remains gated in Pass 8. This keeps the normal acquisition workflow stable while the structured exports are validated. The builder is directly callable as a service and is deterministic for the same inventory, registry, and evidence.

## Physical document and logical exam

A physical document is one immutable acquired or extracted file with a collection-relative path, SHA-256, size, source filename, origin, URL/catalogue provenance, and inventory identity. Multiple physical files may represent one logical exam.

A logical exam is identified by qualification, resolved year, canonical sitting, applicable syllabus edition, and paper number. The ID is a deterministic digest of that coordinate. Filename is evidence, not authority. A portable evidence overlay keyed by SHA-256 or inventory ID can record a stronger verified identity while retaining the misleading source filename and a reason code.

## Curriculum-sensitive paper identity

The packaged `syllabus_paper_registry.json` preserves the proven 2012, 2016, and 2023 curriculum periods, level boundaries, canonical paper names, aliases, source anomalies, and effective working-year ranges. Paper resolution always uses year plus paper number. For example, P8 resolves differently under all three packaged curricula.

Pre-2012 papers are not forced into a later syllabus. They require explicit evidence where the packaged curriculum registry has no applicable edition.

## Physical and canonical sitting

`physical_sitting` preserves the observed month. `canonical_sitting` represents the logical examination cohort. Only explicitly proven adjacent-month cohorts are normalized; there is no general rule that adjacent months always merge. The stored sitting-resolution reason records when the earlier month prevails. Unknown future patterns remain distinct or enter review.

## Multipart papers

One logical exam may own several legitimate physical QP components. `component_type` supports main paper, morning material, afternoon questions, case study, advance material, computer practical, Part I, and Part II. Multipart behavior is inferred from structural evidence rather than a list of special paper numbers. Required components receive `PREFERRED_COMPONENT`; they are not treated as duplicate alternatives merely because they share one logical exam.

## Companion relationships

Relationships are materialized in `relationships.csv`, rather than reconstructed from neighbouring directories at browse time. QPs use `COMPONENT_OF`; solutions and comments use `COMPANION_OF`. Sitting-wide reports remain a distinct document type and can be related at cohort scope without inventing a paper number.

## Asset selection

The portable layer supports:

- `PREFERRED`
- `PREFERRED_COMPONENT`
- `EXACT_DUPLICATE`
- `PARTIAL_COPY`
- `ALTERNATE_COPY`
- `REVIEW_REQUIRED`

Exact SHA-256 copies are preserved with a pointer to the deterministic preferred representative. Partial and alternate decisions require stronger evidence and can be carried through the evidence ledger. The normal service view returns preferred assets, while audit queries can return every physical alternative.

## Review queue

Missing qualification, year, sitting, paper number, or curriculum resolution is never guessed away. `review_queue.csv` records the physical path, available evidence, candidate coordinate, and stable reason codes. A historical gold corpus can close at zero while future portal content legitimately returns `REVIEW_REQUIRED`.

## Output contract and rebuildability

The builder writes beneath `<output-root>/_metadata/structured/`:

```text
documents.csv
logical_exams.csv
relationships.csv
asset_selection.csv
review_queue.csv
validation_summary.json
build_metadata.json
```

CSV exports are authoritative portable derived manifests. `build_metadata.json` records schema/rule version, source inventory hash, registry hash, portable export hash, generation timestamp, software commit, relative-path policy, and a zero source-modification count. Rebuilding with identical inputs produces the same portable export hash.

## Question-bank service

`QuestionBankService` provides list/filter methods for years, sittings, levels, papers and logical exams, plus QP, solution, comment, related-asset, and provenance queries. Local file resolution rejects absolute paths, parent traversal, and resolved paths outside the configured collection root. No arbitrary filesystem browsing route is exposed.

This structured foundation is consumed by the local Question Bank interface. It introduces no OCR, models, embeddings, vector database, cloud API, or RAG implementation; the UI adds no independent identity logic.
