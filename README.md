# ICPAU Corpus Tool

ICPAU Corpus Tool is a local application foundation for controlled collection of the CPA corpus published by the Institute of Certified Public Accountants of Uganda (ICPAU).

## Current status

Pass 4B adds a resumable collection-orchestration service over the established downloader API. It builds INCLUDE-only physical queues, preserves duplicate provenance, plans collision-safe Windows destinations, persists atomic state and attempt manifests, applies bounded retry/auth-pause policy, and exposes structured progress. All Pass 4B execution tests use generated catalogues, fake downloader responses, and temporary directories.

The application does **not** fetch a catalogue, crawl ICPAU, download source files, extract archives, interpret document contents, or expose live collection runs. The Start Collection action remains explicitly disabled. `COLLECTION_READY` is true only when a successfully parsed plan contains no `REVIEW` records; it does not itself authorize execution.

## Requirements

- Python 3.10 or newer
- Internet access during installation so `pip` can obtain declared dependencies, unless they are already cached

## Install and run

From this repository:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
icpau-corpus
```

The command starts the application at <http://127.0.0.1:8765> and opens that address in the default browser. Use `Ctrl+C` in the terminal to stop it. If port 8765 is occupied, the command exits with a clear message; either stop the other service or run `icpau-corpus --port 8766`.

For command options:

```powershell
icpau-corpus --help
```

## Data boundary

Downloaded corpus data is deliberately external to this Git repository. Select an output directory elsewhere on the machine. The ignore rules are a second line of defence, not permission to store corpus files in the project.

The external layout is:

```text
<output-root>/
  corpus/
  _metadata/
    runs/
```

Cookie header values are accepted through the password-style UI field, retained only for the validation request, and never written to configuration, logs, or run ledgers.

## Offline collection preview

Preview does not require a Cookie. Provide:

1. A local catalogue JSON file in the historical ICPAU directory-tree format.
2. An external output root for plan artifacts.

The preview writes:

```text
<output-root>/_metadata/runs/<RUN_ID>/
  source_catalogue.json
  collection_plan.csv
  exclusions.csv
  review_required.csv
  plan_summary.json
```

No PDF, ZIP, or other source document is downloaded.

## Offline orchestration development

`CollectionRunner` requires dependency injection and has no default live downloader. Its generated-fixture tests cover unique queue construction, path collisions, atomic state, interruption/resume, transient retry, authentication pause, secret redaction, and immutable plan/config snapshots. See [COLLECTION_EXECUTION.md](docs/COLLECTION_EXECUTION.md).

## Development

```powershell
pytest
```

See [CORPUS_SCOPE.md](docs/CORPUS_SCOPE.md), [SCOPE_RULE_EVIDENCE.md](docs/SCOPE_RULE_EVIDENCE.md), [ARCHIVE_ACQUISITION_POLICY.md](docs/ARCHIVE_ACQUISITION_POLICY.md), [COLLECTION_EXECUTION.md](docs/COLLECTION_EXECUTION.md), [DOWNLOADER_MIGRATION.md](docs/DOWNLOADER_MIGRATION.md), [REPRODUCIBILITY.md](docs/REPRODUCIBILITY.md), and [DEVELOPMENT_HISTORY.md](docs/DEVELOPMENT_HISTORY.md).
