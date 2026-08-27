# ICPAU Corpus Tool

ICPAU Corpus Tool is a local Windows-oriented application for acquiring and organizing accessible ICPAU CPA materials into a browsable Question Bank. Users provide their own authorized ICPAU session Cookie; the software does not distribute the ICPAU corpus.

## What it does

- previews the scoped CPA collection before any download;
- starts, pauses, resumes, and recovers interrupted collection runs;
- extracts applicable archives and builds a physical inventory;
- identifies logical exams and relates Question Papers, Solutions, and Examiner Comments;
- preserves preferred, duplicate, alternate, partial, and review-required evidence;
- provides local filters, provenance views, and safe browser PDF access.

All source files remain on the user's computer. The local application has no database, cloud service, telemetry, OCR, LLM, embedding, or vector-store dependency.

## Requirements

- Python 3.10 or newer
- Internet access during installation so `pip` can obtain declared dependencies, unless they are already cached

## Install a release package

Create a virtual environment, then install the built wheel without an editable source checkout:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install C:\path\to\icpau_corpus_tool-1.0.0-py3-none-any.whl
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
    structured/
```

Cookie header values are accepted through the password-style UI field and retained only in the running application process for validation and collection requests. They are never written to configuration, logs, HTML responses, URLs, manifests, summaries, or run ledgers. Restarting the application therefore requires Cookie validation again.

Only use access and materials you are authorized to use. This repository and its release packages contain software, generated fixtures, and portable rules—not downloaded ICPAU documents.

## License and corpus notice

The ICPAU Corpus Tool software is licensed under the [MIT License](LICENSE). That license applies only to the software in this repository; it does not grant rights to ICPAU examination papers or other source materials. Users must provide their own authorized ICPAU session Cookie, and any downloaded materials remain local to the user's computer and are not bundled with the software.

## Normal collection workflow

1. Install and start `icpau-corpus`.
2. Enter only the ICPAU session Cookie value and select **Validate Cookie**.
3. Enter the local historical catalogue JSON path and a writable output root outside the repository and protected reference workspaces.
4. Select **Preview Collection** and review catalogue, INCLUDE, EXCLUDE, REVIEW, distinct-download, collision, extension, and category counts.
5. When authentication is `VALID`, `COLLECTION_READY` is true, REVIEW is zero, and no run is active, select **Start Collection**.
6. Review the planned download count, output root, CPA scope, REVIEW count, and resume policy. Select the explicit `Start <count>-file collection` confirmation.
7. Monitor the DOWNLOAD, EXTRACTION, INVENTORY, STRUCTURE, and COMPLETE phases. Pause or Stop settles the current file and leaves the same RUN_ID resumable; neither control deletes files or manifests.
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

## Structured corpus foundation

`StructuredCorpusBuilder` consumes a completed run's `complete_file_inventory.csv`; it does not rescan or duplicate the physical corpus. It writes deterministic portable exports beneath `<output-root>/_metadata/structured/`. The packaged syllabus/paper registry resolves paper number through the applicable 2012, 2016, or 2023 curriculum period, so the same number is not assumed to mean the same paper forever.

Identity evidence stronger than a source filename can be supplied as a portable override ledger keyed by inventory ID or SHA-256. Unresolved identity remains in `review_queue.csv`. Exact duplicates, alternates, and partial copies remain represented; no source is renamed, rewritten, or deleted. See [STRUCTURED_CORPUS.md](docs/STRUCTURED_CORPUS.md).

`QuestionBankService` can list years, sittings, levels, and papers; filter paper number/name and asset availability; find a logical exam; obtain question papers, solutions, comments, related assets, and provenance; and resolve a document only when its collection-relative path remains inside the configured root.

## Question Bank workflow

Open **Question Bank** in the application, enter an external collection output root, and select **Select collection**. If no valid structured index exists, select **Build Question Bank**; the application finds the latest complete physical inventory and performs the local build in the background. Rebuild uses the same source inventory and atomically replaces only derived structured metadata. Browse preferred assets by default, use **Audit / all copies** for duplicates, alternates, and partial copies, and open the review queue when ambiguity remains. See [QUESTION_BANK.md](docs/QUESTION_BANK.md).

All corpus files stay on the user's PC. The application serves known indexed PDFs through localhost only; source PDFs remain unchanged. Question-bank metadata is derived and rebuildable. Preferred copies keep normal browsing uncluttered, while duplicates, alternates, partial copies, and provenance remain available in the audit view. From each logical exam, Question Paper, Solution, and Comment links are available together without another search.

## Development

```powershell
pytest
python -m build
python -m icpau_corpus.package_audit dist\icpau_corpus_tool-1.0.0-py3-none-any.whl
```

Start with the [User Guide](docs/USER_GUIDE.md) and [Troubleshooting](docs/TROUBLESHOOTING.md). Technical references include [CORPUS_SCOPE.md](docs/CORPUS_SCOPE.md), [COLLECTION_EXECUTION.md](docs/COLLECTION_EXECUTION.md), [ARCHIVE_EXTRACTION.md](docs/ARCHIVE_EXTRACTION.md), [STRUCTURED_CORPUS.md](docs/STRUCTURED_CORPUS.md), [QUESTION_BANK.md](docs/QUESTION_BANK.md), and [REPRODUCIBILITY.md](docs/REPRODUCIBILITY.md).
