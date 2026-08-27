# Local Question Bank

## Boundary

The Question Bank is a local read-only view over the portable files in `<output-root>/_metadata/structured/`. `QuestionBankService` is the query and file-resolution boundary. Routes and templates do not parse filenames, infer examination identity, scan the corpus, or maintain a database.

The selected collection root and loaded service exist only in process memory. Switching collections replaces that state; it does not copy or modify either collection.

## Build states

- `NOT_BUILT`: no selected valid structured index.
- `BUILDING`: a single local background build is active.
- `READY`: the build is valid and has no review rows.
- `REVIEW_REQUIRED`: the build is valid and ambiguity is exposed in the review queue.
- `INVALID`: the index is unreadable or a build failed safely.

Normal collection runs STRUCTURE immediately after the complete physical inventory. For an existing collection, enter the output root on the Question Bank page and select **Build Question Bank**. The latest run containing `complete_file_inventory.csv` is used. Rebuild writes a complete staging directory and atomically promotes it; a failed write does not replace an existing valid index. No source PDF, archive, inventory, or manifest is changed.

## Browse behavior

The landing page reports physical-document, logical-exam, question-paper, solution, comment, year, and review counts. Filters cover year, canonical sitting, level, paper number, paper name, and required question-paper/solution/comment availability. Results are paginated.

A logical-exam page groups question papers, solutions, comments, and other material. Preferred assets and multipart preferred components are shown by default. **Audit / all copies** also exposes exact duplicates, alternate copies, partial copies, status, hashes, collection-relative paths, physical sitting evidence, and review reasons. Canonical sitting remains primary while a differing physical label remains visible.

## Local document security

PDF links contain only a structured `document_id`. The `/documents/<document_id>` route resolves it through `QuestionBankService.resolve_local_file`. Absolute paths, parent traversal, paths resolving outside the selected collection root, missing files, unknown IDs, and an unavailable Question Bank are rejected. There is no arbitrary path parameter or directory-listing endpoint.

## Privacy and network behavior

Question Bank browsing and building require no Cookie and make no ICPAU request. Existing authentication values remain memory-only and are not included in Question Bank responses or structured manifests. Generated test fixtures use reserved `example.invalid` provenance strings and local TestClient requests only.
