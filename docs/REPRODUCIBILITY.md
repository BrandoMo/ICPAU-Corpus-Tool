# Reproducibility Standard

## Release boundary

A release build begins from a clean checkout containing source, documentation, configuration, and deterministic evidence only. Downloaded corpus files, historical run outputs, Cookies, and reference workspaces are not build inputs. Runtime templates, CSS, default scope configuration, and deterministic scope evidence are package data beneath `icpau_corpus/resources`; the installed application does not resolve them through a development checkout.

Pass 6A proves offline deployability. It does not authorize live ICPAU acceptance and does not enable Start Collection.

## Build

On Windows with Python 3.10 or newer:

```powershell
git status --short
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[test]"
python -m pip install build
python -m build
python -m icpau_corpus.package_audit dist\icpau_corpus_tool-0.1.0-py3-none-any.whl
```

The audit fails on packaged PDF, ZIP, JPG/JPEG, DOC/DOCX, `.part`, Cookie/`.env`, corpus/output/run/freeze directories, historical run IDs, or developer-machine path signatures.

## Fresh wheel installation

Create an acceptance directory outside the source checkout and historical corpus locations:

```powershell
cd C:\safe\temporary\acceptance
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install C:\path\to\dist\icpau_corpus_tool-0.1.0-py3-none-any.whl
.\.venv\Scripts\icpau-corpus.exe --no-browser
```

Do not use `pip install -e`, add the source tree to `PYTHONPATH`, or run from the repository's `src` directory. Confirm `icpau_corpus.__file__` resolves inside the fresh environment's `site-packages`.

The expected URL is <http://127.0.0.1:8765>. Verify HTTP 200 for `/` and `/static/styles.css`, default scope loading, and the disabled **Start Collection — Not Enabled Yet** control. Stop the server cleanly after verification.

## Offline service validation

Run `scripts/release_acceptance_6a.py` using the fresh environment's Python and an external generated-output directory. The driver blocks external networking and uses only generated catalogue, PDF-byte, ZIP, and downloader fixtures. It verifies:

- INCLUDE, EXCLUDE, REVIEW, and `COLLECTION_READY` planning;
- queue creation, generated success/failure, resume, manifests, final run state, and synthetic-secret redaction;
- mixed and nested archive extraction, non-target skipping, archive retention, inventory, and complete report;
- zero external network calls.

All runtime output must stay below the supplied acceptance directory. No output may be written into `site-packages`, the source repository, or either historical reference workspace.

## Reinstall and sdist

Uninstall `icpau-corpus-tool`, reinstall the exact same wheel with `--no-deps`, and repeat the localhost HTTP check. When practical, create a second clean environment, install the `.tar.gz` sdist, and repeat the launch check.

## Source verification and record

Separately run:

```powershell
pytest
python -m compileall -q src tests scripts
git diff --check
```

Record the source commit and dirty flag, package version, wheel/sdist names, sizes and SHA-256 values, installed import path, HTTP results, offline-service results, reinstall/sdist results, prohibited-payload count, test count, external request count, and final release-preflight status in `reports/release_preflight_report.json`.

## Pass 6A verified artifact snapshot

The offline preflight from baseline commit `a0c146d1d113e45e0b08cc2b337aa640f2a31666` produced:

- `icpau_corpus_tool-0.1.0-py3-none-any.whl` — 48,010 bytes — SHA-256 `68244a064520e700e557d987ec4c8e90032987820cf57864994d92e33d04a1e9`;
- `icpau_corpus_tool-0.1.0.tar.gz` — 58,089 bytes — SHA-256 `0252bdce7cf84b24c38caaae9c79b5b235e5eb07ddad251a0445e13ad966d545`.

The wheel contained 30 files with zero prohibited payloads. Fresh wheel installation, offline fixture validation, uninstall/reinstall, final home/static HTTP 200 checks, and a separate sdist installation/HTTP check passed. The source suite passed 123 tests. The authoritative machine-readable record is `reports/release_preflight_report.json`.
