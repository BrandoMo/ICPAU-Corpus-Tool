# ICPAU Corpus Tool

ICPAU Corpus Tool is a local application foundation for controlled collection of the CPA corpus published by the Institute of Certified Public Accountants of Uganda (ICPAU).

## Current status

Pass 1 provides a deployable Python package, a one-command local FastAPI application, configuration loading, and a safe placeholder interface. It does **not** authenticate with ICPAU, validate real session cookies, access ICPAU, or download files. Authentication and downloader migration are planned for Pass 2.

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

## Development

```powershell
pytest
```

See [CORPUS_SCOPE.md](docs/CORPUS_SCOPE.md), [REPRODUCIBILITY.md](docs/REPRODUCIBILITY.md), and [DEVELOPMENT_HISTORY.md](docs/DEVELOPMENT_HISTORY.md).

