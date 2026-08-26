# Corpus Scope

## Purpose

Pass 3 decides what belongs in the intended CPA collection before any download begins. Classification is entirely offline and uses only explicit catalogue hierarchy evidence. Every catalogue reference receives `INCLUDE`, `EXCLUDE`, or `REVIEW`; no reference silently disappears.

Acquisition scope is not document identity. The planner does not read document contents, infer question-paper identity from filenames, apply Sieve logic, or repair the historical corpus.

## Included

The target qualification is CPA, including the evidence-backed catalogue labels `CPA`, `CPA(U)`, `CPA Previous`, and `CPA Solutions November 2017`.

CPA references are included only when they occur in these exact normalized portal branches:

- `PAST PAPERS` → `question_papers`
- `SOLUTIONS` → `solutions`
- `COMMENTS` → `comments`
- `MODEL PAPERS 2023` → `model_material`

CPA model papers and model solutions remain legitimate CPA acquisition material. They receive `INCLUDE_CPA_MODEL_MATERIAL`; the planner does not mislabel them as ordinary examination sittings.

## Excluded before download

Explicit hierarchy labels for ATD, ATC, and CTA are excluded before download. `ATD Previous` is an evidence-backed ATD alias. Exact hierarchy-label matching prevents loose fragments such as `ATC` inside an unrelated CPA filename from causing exclusion.

Three narrow top-level student branches are excluded based on the historical catalogue and mature downloader selection boundary:

- `STUDENT ENGAGEMENT WEBINARS`
- `ENGAGEMENT SEMINAR`
- `seminar_presentations`

These rules avoid webinar, recording, presentation, and seminar archives that are outside the exam-material acquisition scope. They match exact normalized branch labels, not broad words anywhere in a filename.

Exclusions happen before download to reduce unnecessary data transfer and preserve an auditable answer to “why was this item not collected?” Every excluded reference is written to `exclusions.csv`.

## Review

`REVIEW` means the local catalogue does not provide enough explicit evidence for deterministic CPA inclusion or a known exclusion. These references receive `REVIEW_UNKNOWN_SCOPE` and appear only in `review_required.csv`, never mixed with exclusions.

Pass 3 defines no override. A later collection workflow must not start while unresolved review records remain unless a deliberate policy is separately sanctioned.

## Duplicate references

Each catalogue reference remains in the plan, including duplicates. The first normalized source URL becomes the canonical source reference; later occurrences point to it and are marked `is_duplicate_reference=true`. Duplicate references therefore remain auditable but do not increase the unique download count.

## Boundaries

Pass 3 does not perform portal access, downloading, ZIP extraction, Sieve classification, deduplication, historical month/paper corrections, logical-QP repairs, curriculum completeness work, or corpus copying.
