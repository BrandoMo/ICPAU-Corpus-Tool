# User Guide

## Install and start

On Windows, create a virtual environment and install the project or release wheel:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install .
icpau-corpus
```

Use `icpau-corpus --no-browser` when you do not want the browser opened automatically. The application listens on localhost; it is not a hosted service.

## Collect materials

1. Paste only the value of your own ICPAU session Cookie and select **Validate Cookie**. It stays in process memory and is never persisted.
2. Enter the local catalogue JSON and an external output directory. The output must be outside this source repository and protected reference workspaces.
3. Select **Preview Collection**. Review included, excluded, review, duplicate, category, and distinct-download counts.
4. Select **Start Collection**, review the confirmation, and confirm. Monitor download, extraction, inventory, structure, and completion.
5. **Pause** or **Stop** settles the current file and leaves the run resumable. If the Cookie expires, validate a new value and select **Resume**.
6. After restarting the application, use **Find Existing Runs**, select the run, validate a current Cookie, and resume. Already-valid files are not downloaded again.

Archives remain unchanged. Eligible CPA members are extracted to collision-safe paths. Counts distinguish catalogue references, portal downloads, downloaded sources, extracted members, and complete physical files.

## Use the Question Bank

Open **Question Bank**, select the external collection root, and build the index if needed. Rebuild changes derived metadata only; source documents remain unchanged.

Filter by year, canonical sitting, level, paper number, paper name, or availability of Question Paper, Solution, and Comment. A logical-exam page keeps these materials together. Multipart papers show each physical component separately. Preferred assets appear normally; **Audit / all copies** exposes duplicates, alternates, partial copies, preferred pointers, hashes, paths, and evidence. The review queue keeps unresolved identity visible.

**View PDF** opens a known indexed local document through localhost. Arbitrary paths and directory browsing are not supported.
