# Archive Acquisition Policy

## Purpose

An archive can prove source provenance without automatically being necessary to download. The planner therefore keeps two separate questions:

1. Does the archive contain target CPA material?
2. Is the archive needed to obtain target material that has no independently available catalogue source?

This distinction avoids spending bandwidth on a large mixed archive merely because it contains one relevant member. It also prevents the opposite error: excluding a mixed container when it is the only local-evidence-backed source for desired CPA material.

## Deterministic classifications

| Classification | Meaning | Planner outcome |
|---|---|---|
| `REQUIRED_TARGET_ARCHIVE` | Target-only archive with at least one CPA member unavailable directly. | INCLUDE |
| `REDUNDANT_TARGET_ARCHIVE` | Target-only archive whose CPA members are all independently available. | EXCLUDE |
| `MIXED_ARCHIVE_TARGET_MEMBERS_AVAILABLE_DIRECTLY` | Mixed target/non-target archive whose CPA members are all independently available. | EXCLUDE |
| `MIXED_ARCHIVE_TARGET_MEMBERS_NOT_FULLY_AVAILABLE` | Mixed archive with at least one CPA member unavailable independently. | INCLUDE |
| `NON_TARGET_ARCHIVE` | Members are recognized and none are CPA. | EXCLUDE |
| `UNKNOWN_ARCHIVE` | Member recognition or coverage is incomplete. | REVIEW |

Unknown evidence is never converted into inclusion or exclusion merely to clear the review queue. `reports/archive_scope_analysis.csv` is the small, checked-in evidence input used for reviewed historical generic archives. The Python policy recomputes and validates each classification from its counts; the CSV does not bypass the general rule.

## Historical Pass 4A findings

The analysis used existing local download manifests, extraction ledgers, extracted-member paths, archive provenance, and SHA-256 values. It made no ICPAU request and performed no extraction.

- `Students/Comments/comments.zip` is mixed: 157 recognized CPA members and 52 recognized non-CPA members. None of the 157 CPA member hashes is independently covered, so the archive is required.
- The `Students/SOLUTIONS/Solutions.zip` and `Students/Solutions/Solutions.zip` catalogue records have different case-sensitive portal paths but the same local SHA-256, `6d1a2771e7dbe55198b4d64605ea5e71af14a1da1d191b8a77d51c06bf5b9c0e`. Each evidence view contains 132 CPA and 78 non-CPA members; 114 CPA members are covered independently and 18 are not. They represent the same required mixed archive source.

The planner preserves both catalogue references for auditability, marks the second as a duplicate archive-content reference, and supplies the canonical archive-content record. Its estimated distinct-source count therefore collapses proven identical archive hashes without conflating ordinary case-sensitive URLs. A later collection execution design must consume this identity without losing either provenance record.

## Download and extraction boundary

When a future authorized collector downloads a required ZIP, the source ZIP must be retained as provenance. How, when, and where ZIP members are extracted belongs to a later execution pass. Pass 4A implements neither downloads nor extraction.
