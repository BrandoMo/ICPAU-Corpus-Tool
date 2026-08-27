# ICPAU Corpus Tool

ICPAU Corpus Tool is a local application foundation for controlled collection of the CPA corpus published by the Institute of Certified Public Accountants of Uganda (ICPAU).

## Current status

Pass 5 adds safe, resumable offline extraction of plan-eligible ZIPs and complete physical-file inventory/reporting. It preserves original archives, applies member-level CPA scope, recurses through nested archives with lineage, rejects unsafe paths, enforces configurable resource limits, and inventories downloaded plus extracted files. All extraction tests use generated archives and temporary directories.

The application does **not** fetch a catalogue, crawl ICPAU, download source files, process real archives, interpret document contents, or expose live collection runs. The extraction and orchestration services are callable pipeline boundaries but are not wired to a live UI action. The Start Collection action remains explicitly disabled. `COLLECTION_READY` is true only when a successfully parsed plan contains no `REVIEW` records; it does not itself authorize execution.

## Requirements

- Python 3.10 or newer
- Internet access during installation so `pip` can obtain declared dependencies, unless they are already cached

## Install a release package

Create a virtual environment, then install the built wheel without an editable source checkout:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install C:\path\to\icpau_corpus_tool-0.1.0-py3-none-any.whl
icpau-corpus
```

The command starts the application at <http://127.0.0.1:8765> and opens that address in the default browser. Use `Ctrl+C` in the terminal to stop it. If port 8765 is occupied, stop the other service or run `icpau-corpus --port 8766`. Use `icpau-corpus --no-browser` for unattended verification.

For command options:

```powershell
icpau-corpus --help
```

## Install from source for development

From this repository:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
icpau-corpus
```

Editable installation is for development only; normal release acceptance installs the wheel non-editably.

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

No PDF, ZIP, or other source document is downloaded. Future authorized collection runs write queue, state, download-manifest, failure, extraction-manifest, complete-inventory, and complete-report artifacts beneath `<output-root>/_metadata/runs/<RUN_ID>/`; original and extracted physical files remain beneath `<output-root>/corpus/`. Live collection is not enabled in the current UI.

## Offline orchestration development

`CollectionRunner` requires dependency injection and has no default live downloader. Its generated-fixture tests cover unique queue construction, path collisions, atomic state, interruption/resume, transient retry, authentication pause, secret redaction, and immutable plan/config snapshots. See [COLLECTION_EXECUTION.md](docs/COLLECTION_EXECUTION.md).

## Offline archive extraction and inventory

`ArchiveExtractor` accepts only plan-eligible completed ZIP sources for one run. It keeps source ZIPs unchanged, filters members using the established qualification rules, writes collision-safe derived paths, records a full extraction manifest, and resumes without rewriting valid outputs. `build_complete_inventory` reconciles downloaded sources and extracted members while keeping catalogue-reference, planned-download, and complete-physical-file totals distinct. Neither service performs network access or runs automatically from the UI. See [ARCHIVE_EXTRACTION.md](docs/ARCHIVE_EXTRACTION.md).

## Development

```powershell
pytest
python -m build
python -m icpau_corpus.package_audit dist\icpau_corpus_tool-0.1.0-py3-none-any.whl
```

See [CORPUS_SCOPE.md](docs/CORPUS_SCOPE.md), [SCOPE_RULE_EVIDENCE.md](docs/SCOPE_RULE_EVIDENCE.md), [ARCHIVE_ACQUISITION_POLICY.md](docs/ARCHIVE_ACQUISITION_POLICY.md), [COLLECTION_EXECUTION.md](docs/COLLECTION_EXECUTION.md), [ARCHIVE_EXTRACTION.md](docs/ARCHIVE_EXTRACTION.md), [DOWNLOADER_MIGRATION.md](docs/DOWNLOADER_MIGRATION.md), [REPRODUCIBILITY.md](docs/REPRODUCIBILITY.md), and [DEVELOPMENT_HISTORY.md](docs/DEVELOPMENT_HISTORY.md).
