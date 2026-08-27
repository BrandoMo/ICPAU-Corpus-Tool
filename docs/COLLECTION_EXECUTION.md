# Collection Execution

## Status and safety boundary

Pass 4B implements collection-level orchestration and tests it entirely with generated catalogues, fake downloader services, and temporary output directories. It does not authorize or expose live collection. `COLLECTION_READY` means scope planning is complete; the production **Start Collection — Not Enabled Yet** control remains disabled.

`CollectionRunner` has no default network implementation. A caller must inject a downloader compatible with the established Pass 2 `download_file(source_url, destination_path, cookie)` structured API. This keeps HTTP, URL normalization, Cookie headers, atomic `.part` promotion, and PDF/ZIP validation in the existing downloader rather than creating a second downloader.

## Plan to queue conversion

Run creation requires a complete `CollectionPlan` with zero REVIEW records. Only INCLUDE records are considered. EXCLUDE and REVIEW are never converted into execution skips or jobs.

Physical identity is determined from existing planner semantics:

1. Proven archive SHA-256 equivalence, when available.
2. Otherwise the canonical normalized catalogue-source reference.

One physical identity produces one queue job. Every included catalogue record ID remains in that job's `provenance_record_ids`, so duplicate removal does not discard provenance. The historical case-variant Solutions ZIP records consequently produce one archive job.

## Models and states

Each `CollectionItem` retains its representative and canonical catalogue IDs, all provenance IDs, source URL, original portal path, filename, extension, category, qualification, scope reason/rule, planned destination, queue position, attempts, latest outcome, HTTP status, byte count, SHA-256, validation status, sanitized error fields, and timestamps.

Item states are:

- `PENDING`
- `RUNNING`
- `DOWNLOADED_VALID`
- `EXISTS_VALID`
- `FAILED`
- `BLOCKED`
- `SKIPPED_DUPLICATE_REFERENCE` (defined for explicit lifecycle interoperability; physical duplicates are currently represented as provenance on one job rather than emitted as queue items)

Implemented run states are `PLANNED`, `RUNNING`, `PAUSED`, `PAUSED_AUTH_REQUIRED`, `COMPLETED`, and `COMPLETED_WITH_FAILURES`.

## Destination planning and collisions

Destinations are planned before execution under:

```text
<output-root>/corpus/<safe preserved portal hierarchy>
```

The planner preserves meaningful hierarchy and does not infer examination identities. Windows-invalid characters are replaced, trailing spaces/dots are removed, and reserved device names are prefixed. Collision comparison is case-insensitive. If two distinct physical sources collapse to the same Windows path, the later path receives a stable ten-character suffix derived from source identity. Both original and resolved relative paths, plus `collision_resolved`, remain in queue metadata. No destination is silently overwritten.

## Run artifacts

Each new run receives a unique `RUN_ID`. Resume and item retries retain that ID. Artifacts are written outside Git:

```text
<output-root>/
  corpus/
  _metadata/runs/<RUN_ID>/
    source_catalogue.json
    collection_plan.csv
    download_queue.csv
    collection_state.json
    download_manifest.csv
    failures.csv
    run_summary.json
    acquisition_scope_snapshot.yaml
```

The planner also retains its normal exclusion, review, and plan-summary artifacts in the same run directory.

`download_manifest.csv` is an attempt ledger: one row per structured downloader result. `failures.csv` is regenerated from current unresolved FAILED/BLOCKED jobs, so a successful retry removes the item from that report without erasing earlier attempts.

## Persistence and resume

State, queue, failure report, attempt manifest, and summary use temporary-file plus atomic replacement. State is persisted before a job is delegated and after each result.

On resume, successful jobs are checked with the established local file validator. A still-valid file is marked `EXISTS_VALID` and is not delegated again. A missing or invalid previously completed file is returned to PENDING with a discrepancy message, allowing the downloader's normal safe behavior to reacquire it. Eligible transient failures are returned to PENDING within the configured attempt limit. Deterministic invalid-content and zero-byte outcomes remain BLOCKED.

The default policy permits at most two attempts. `NETWORK_ERROR` is retryable; `DOWNLOAD_FAILED` is retryable only for configured transient categories such as `HTTP_ERROR` or `INCOMPLETE_RESPONSE`. Unsafe URLs and local deterministic failures are blocked. The values live under `collection_execution` in `config/acquisition_scope.yaml`; there are no infinite automatic loops.

## Authentication pause and secrets

`AUTH_FAILED` immediately marks the item BLOCKED, sets the run to `PAUSED_AUTH_REQUIRED`, persists the remaining PENDING queue, and stops delegation. Resume represents a caller supplying a new in-memory authentication context; the blocked auth item is then eligible to run again.

Cookie values are never fields in collection models. Before persistence, error text is control-character-cleaned, length-limited, and stripped of the active Cookie value. Restarted processes must receive a current Cookie again. Tests scan every run artifact to prove the fake secret is absent.

## Reproducibility

Run state and summary record:

- deterministic plan SHA-256;
- SHA-256 of the copied `collection_plan.csv`;
- source-catalogue SHA-256;
- acquisition-scope SHA-256 and policy version;
- an exact acquisition-scope snapshot;
- Git commit and dirty-worktree flag when Git is available;
- installed package version as release fallback.

Resume rejects a supplied plan, current scope configuration, or persisted plan artifact whose hash differs from the run snapshots. Scope decisions are never rebuilt silently during a run.

## Progress service and offline tests

`CollectionRunner.progress()` returns completed/total, current item, downloaded/existing/failure/pending counts, and run state for UI/service consumers. Templates do not parse ledger files.

Pass 4B does not add a UI simulation button. Offline behavior is demonstrated through dependency-injected fake services covering success, existing valid files, transient failures, authentication pause, zero-byte responses, invalid content, interruption, restart, and retry. These tests make zero network requests and write only generated files under pytest temporary directories.

ZIP jobs are downloaded/validated only by the existing downloader in a future authorized live workflow. The separate Pass 5 `ArchiveExtractor` and inventory builder can consume a completed run, but are not automatically chained or exposed for live execution. See [ARCHIVE_EXTRACTION.md](ARCHIVE_EXTRACTION.md). Neither service performs document classification, Sieve logic, curriculum inference, or historical correction.

## Pass 6B controlled live acceptance

The web application exposes a separate **Run Controlled Live Acceptance** action only after the normal authentication service returns `VALID`. The validated Cookie header is held in a one-shot in-memory context, consumed by the explicit click, and never rendered, logged, or persisted.

This action is not general collection execution. Its immutable backend plan contains two locally evidenced, known-small CPA PDFs and enforces a hard maximum of three physical downloads. One selected portal path contains an ampersand and must normalize to one `%26` escape, never raw `&` or `%2526`. No ZIP is selected because the local evidence already supports the required two-PDF sample.

Acceptance output is limited to `D:\ICPAU_Corpus_Live_Acceptance\<RUN_ID>`. The action uses the production planner, URL normalizer, downloader, atomic file validation, collection runner, resume path, manifests, and inventory builder. It stops on the first sample failure without substituting another URL. After a successful first pass, production resume must mark both files `EXISTS_VALID` without another downloader call. The external `live_acceptance_report.json` is labelled `LIVE ACCEPTANCE SAMPLE` and records the bounded results and secret audit without storing the Cookie.

The separate **Start Collection — Not Enabled Yet** control remains disabled. Controlled acceptance does not enable or execute full collection.
