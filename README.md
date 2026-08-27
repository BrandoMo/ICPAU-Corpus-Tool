# ICPAU Corpus Tool

ICPAU Corpus Tool is a local application foundation for controlled collection of the CPA corpus published by the Institute of Certified Public Accountants of Uganda (ICPAU).

## Current status

Pass 7 wires the established authentication, catalogue parser, scope classifier, planner, secure downloader, resumable `CollectionRunner`, archive extractor, and complete-inventory builder into the normal local web application. The UI can preview, explicitly confirm, start, monitor, pause, stop safely, discover, and resume collection runs. One local worker thread keeps long downloads out of the FastAPI request thread; no external task queue or cloud service is used.

The acquisition workflow is operational, but the future question-bank interface is not implemented. `COLLECTION_READY` still means only that planning has zero `REVIEW` records. Start also requires valid in-memory authentication, a writable external output root, an explicit preview, no active execution, and a second confirmation.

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

Cookie header values are accepted through the password-style UI field and retained only in the running application process for validation and collection requests. They are never written to configuration, logs, HTML responses, URLs, manifests, summaries, or run ledgers. Restarting the application therefore requires Cookie validation again.

## Normal collection workflow

1. Install and start `icpau-corpus`.
2. Enter only the ICPAU session Cookie value and select **Validate Cookie**.
3. Enter the local historical catalogue JSON path and a writable output root outside the repository and protected reference workspaces.
4. Select **Preview Collection** and review catalogue, INCLUDE, EXCLUDE, REVIEW, distinct-download, collision, extension, and category counts.
5. When authentication is `VALID`, `COLLECTION_READY` is true, REVIEW is zero, and no run is active, select **Start Collection**.
6. Review the planned download count, output root, CPA scope, REVIEW count, and resume policy. Select the explicit `Start <count>-file collection` confirmation.
7. Monitor the DOWNLOAD, EXTRACTION, INVENTORY, and COMPLETE phases. Pause or Stop settles the current file and leaves the same RUN_ID resumable; neither control deletes files or manifests.
8. If the portal session expires, validate a new Cookie and select **Resume**. Existing valid files are revalidated and not transferred again.
9. After an application restart, enter the output root, select **Find Existing Runs**, choose the incomplete run, validate a Cookie, and resume it.

The UI displays the local output and report paths. It deliberately does not expose an arbitrary filesystem-browsing endpoint.

## Collection preview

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

No PDF, ZIP, or other source document is downloaded during preview. A confirmed collection writes queue, state, download-manifest, failure, extraction-manifest, complete-inventory, and complete-report artifacts beneath `<output-root>/_metadata/runs/<RUN_ID>/`; original and extracted physical files remain beneath `<output-root>/corpus/`.

## Collection execution and recovery

The web orchestration layer injects the established production `download_file` implementation into `CollectionRunner`; automated tests inject fakes instead. A single guarded background thread dispatches one item at a time through the runner. Progress is polled from a local JSON endpoint and remains persisted in the normal run artifacts. Cooperative pause is checked before each new item, so an in-flight atomic download settles safely before state becomes `PAUSED`.

Existing JSON state is the run-history store. Resume keeps the same RUN_ID, revalidates completed files, recovers an item left `RUNNING` by process termination, and retries only where the configured runner policy permits. See [COLLECTION_EXECUTION.md](docs/COLLECTION_EXECUTION.md).

## Offline archive extraction and inventory

After a successful download stage, `ArchiveExtractor` accepts only plan-eligible completed ZIP sources from that run. It keeps source ZIPs unchanged, filters members using the established qualification rules, writes collision-safe derived paths, records a full extraction manifest, and resumes without rewriting valid outputs. `build_complete_inventory` then reconciles downloaded sources and extracted members.

Final reporting deliberately distinguishes catalogue references, included references, unique planned portal downloads, downloaded source files, extracted target members, and complete physical collection files. These counts are not interchangeable. See [ARCHIVE_EXTRACTION.md](docs/ARCHIVE_EXTRACTION.md).

## Development

```powershell
pytest
python -m build
python -m icpau_corpus.package_audit dist\icpau_corpus_tool-0.1.0-py3-none-any.whl
```

See [CORPUS_SCOPE.md](docs/CORPUS_SCOPE.md), [SCOPE_RULE_EVIDENCE.md](docs/SCOPE_RULE_EVIDENCE.md), [ARCHIVE_ACQUISITION_POLICY.md](docs/ARCHIVE_ACQUISITION_POLICY.md), [COLLECTION_EXECUTION.md](docs/COLLECTION_EXECUTION.md), [ARCHIVE_EXTRACTION.md](docs/ARCHIVE_EXTRACTION.md), [DOWNLOADER_MIGRATION.md](docs/DOWNLOADER_MIGRATION.md), [REPRODUCIBILITY.md](docs/REPRODUCIBILITY.md), and [DEVELOPMENT_HISTORY.md](docs/DEVELOPMENT_HISTORY.md).
