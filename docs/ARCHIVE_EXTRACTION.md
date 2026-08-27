# Archive Extraction and Complete Inventory

## Status and service boundary

Pass 5 implements an offline, callable post-download service. The intended future sequence is `CollectionRunner` completion, `ArchiveExtractor`, then `build_complete_inventory`. That sequence is not wired to the UI or enabled for live collection. Tests create their own small ZIPs and files in temporary directories.

`ArchiveExtractor.extract(run_directory)` derives candidates only from completed ZIP jobs in that run's `collection_state.json`. A workflow may instead pass explicit `ArchiveSource` records. In both cases, every candidate must be an `INCLUDE` source. The service never searches arbitrary folders for ZIPs and never makes network requests.

## Archive retention and output layout

Downloaded ZIP bytes are source evidence. The extractor reads but never deletes, rewrites, or replaces an original archive. Derived files are placed beside the archive hierarchy beneath a predictable directory:

```text
corpus/Students/SOLUTIONS/Solutions.zip
corpus/Students/SOLUTIONS/Solutions__extracted/...
corpus/Students/SOLUTIONS/Solutions__extracted/Nested__extracted/...
```

Windows-invalid component characters and reserved names use the same sanitizer as download destination planning. Case-only, same-name, and sanitization collisions receive a deterministic identity-hash suffix; no member silently overwrites another. The manifest retains both the original member path and resolved local path.

## Mixed archives and member scope

Archive eligibility and member eligibility are separate decisions. A generic Comments or Solutions archive may be required because it contains CPA-only material, while also containing ATD, ATC, or CTA material.

Member classification reuses `ScopeClassifier.qualification_from_member_path`. Exact qualification directory components have precedence, followed by exact or anchored filename labels, then an inherited qualification for nested context. Loose substring matching, OCR, and model inference are not used.

- Deterministic CPA evidence: `EXTRACT_TARGET_MEMBER`.
- Deterministic ATD, ATC, or CTA evidence: `SKIP_NON_TARGET_MEMBER`.
- Unknown scope: `REVIEW_MEMBER`; it is not extracted.
- Nested ZIPs use `NESTED_ARCHIVE_TARGET`, `NESTED_ARCHIVE_NON_TARGET`, or review as appropriate.

Target-member coverage metadata can be `DIRECTLY_AVAILABLE`, `ARCHIVE_ONLY`, or `UNKNOWN_COVERAGE`. Both directly available and archive-only target members may be extracted. Acquisition preserves provenance and does not perform physical deduplication.

## Recursive extraction and provenance

Nested ZIPs are processed deterministically up to the configured depth. SHA-256 identifies every container. Each inspected relationship records the immediate container hash, parent archive hash, root downloaded archive path, member path, nesting depth, source catalogue record, and source URL. `archive_member_chain` distinguishes identical nested bytes reached through different member paths, so sibling provenance is never globally collapsed. A hash repeated in the active ancestry is recorded for review rather than recursed into again.

The per-run `extraction_manifest.csv` records every inspected member, including skipped, reviewed, unsafe, failed, nested, and extracted members. Outcomes are:

- `EXTRACTED_VALID`, `EXISTS_VALID`
- `SKIPPED_NON_TARGET`, `SKIPPED_SCOPE_EXCLUDED`
- `NESTED_ARCHIVE_EXTRACTED`
- `INVALID_ARCHIVE`, `UNSAFE_MEMBER_PATH`
- `SAFETY_LIMIT_EXCEEDED`, `EXTRACTION_FAILED`, `REVIEW_REQUIRED`

## Path and resource safety

Absolute paths, drive-qualified paths, and any `..` traversal are rejected before a write. Writes remain under the selected external output root. Extracted payloads are written to `.part`, validated using the established local file validator, and atomically promoted.

Conservative defaults in `config/acquisition_scope.yaml` limit:

- recursive nesting depth;
- total validated extracted bytes per run;
- inspected member relationships per run;
- per-member compression ratio.

Limits produce structured manifest outcomes; they do not silently truncate. Original archives remain untouched.

## Resume

`extraction_state.json` and `extraction_manifest.csv` are atomically replaced after progress. On restart, an extracted path whose SHA-256 still matches its manifest row becomes `EXISTS_VALID` and is not rewritten. A missing or mismatched output is safely re-extracted to a temporary path and atomically promoted after validation. Existing relationship rows are reconciled rather than duplicated.

## Complete physical-file inventory

`build_complete_inventory(run_directory)` produces one row per physical file across both completed downloads and valid extracted members:

- `DOWNLOADED_SOURCE`
- `EXTRACTED_MEMBER`
- `NESTED_EXTRACTED_MEMBER`

Rows include path, filename, extension, size, SHA-256, origin, run ID, qualification/category where deterministic, source URL/catalogue ID, root parent archive path, immediate containing archive hash, archive member chain, and member path. Every legitimately extracted format is inventoried; there is no conversion or PDF-only filter.

Each run owns an immutable `complete_file_inventory.csv`. A byte-identical rebuild is allowed; a differing rebuild is rejected. `_metadata/complete_file_inventory_latest.csv` is an atomically replaced current copy. Reports are emitted as `complete_collection_report.txt` and `.json`.

## Count semantics

Three totals are deliberately distinct:

1. Catalogue references are logical portal catalogue rows.
2. Unique planned downloads are physical portal-source jobs after plan-level source equivalence.
3. Complete physical collection files are retained downloaded sources plus valid extracted members.

The complete report presents all three and separately reports archive, nested-member, skip, review, failure, extension, and byte totals. It never describes URL/download counts as the whole physical collection.

## Out of scope

Pass 5 performs no live download or crawl, PDF content classification, question-paper detection, solution matching, paper numbering, curriculum assignment, OCR, model inference, format conversion, or corpus deduplication. Real archive processing and live workflow wiring require a separately authorized controlled acceptance pass.
