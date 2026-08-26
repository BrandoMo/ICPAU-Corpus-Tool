# Reproducibility Standard

A fresh-machine reproduction begins with a clean checkout containing source code and configuration only—never copied corpus files or historical run outputs.

On Windows with Python 3.10 or newer:

```powershell
git clone <repository-url>
cd ICPAU_Corpus_Tool
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[test]"
pytest
icpau-corpus
```

The expected local URL is <http://127.0.0.1:8765>. The browser should open automatically. Use `icpau-corpus --no-browser` in unattended verification.

Reproduction records should state the Git commit, Python version, installation command, test result, and any explicitly selected external output path. Dependency locking and downloader-specific provenance will be added when those components exist.

