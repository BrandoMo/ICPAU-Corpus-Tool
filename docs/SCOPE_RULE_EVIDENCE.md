# Scope Rule Evidence

The rules below were derived read-only from `D:\PROJECT_FILES\SMART_BANK\dir_tree.json`, the frozen mature downloader’s `is_exam_material` branch-selection behavior, and its existing URL regression tests. The historical catalogue contains `Students/<branch>/...` hierarchy nodes with file fields `text`, `href`, and `color`.

All labels are whitespace-normalized and case-insensitive, then compared as complete hierarchy components or complete student-branch labels. Filename substring matching is not used for qualification or category decisions.

| Rule ID | Decision | Historical evidence and example | Reason and false-positive control | Tests |
|---|---|---|---|---|
| `INCLUDE_CPA_QUESTION_PAPERS` | INCLUDE | `Students/PAST PAPERS/CPA/...` | Exact `PAST PAPERS` branch plus exact CPA hierarchy label. | `test_known_cpa_materials_are_included` |
| `INCLUDE_CPA_SOLUTIONS` | INCLUDE | `Students/SOLUTIONS/CPA/...` and `Students/SOLUTIONS/CPA Previous/...` | Exact solutions branch and CPA alias; no filename inference. | `test_known_cpa_materials_are_included` |
| `INCLUDE_CPA_COMMENTS` | INCLUDE | `Students/COMMENTS/CPA/...` | Exact comments branch and CPA hierarchy label. Comments remain acquisition scope, not asserted document identity. | `test_known_cpa_materials_are_included` |
| `INCLUDE_CPA_MODEL_MATERIAL` | INCLUDE | `Students/MODEL PAPERS 2023/MODEL PAPERS/CPA/CPA 1 - Financial Accounting - Paper 1 Solutions.pdf` | Preserves legitimate CPA model material. Requires exact model branch and CPA hierarchy component. | `test_known_cpa_materials_are_included` |
| `EXCLUDE_QUALIFICATION_ATD` | EXCLUDE | `Students/COMMENTS/ATD/2016/November/...` and `ATD Previous` | Exact ATD/ATD Previous hierarchy component; does not search arbitrary filename substrings. | `test_explicit_non_cpa_qualifications_are_excluded` |
| `EXCLUDE_QUALIFICATION_ATC` | EXCLUDE | `Students/Solutions/ATC/...` | Exact ATC hierarchy component. Historical ATC-named ZIPs placed under an ATD directory remain classified by their explicit ATD hierarchy, not guessed from filenames. | `test_explicit_non_cpa_qualifications_are_excluded` |
| `EXCLUDE_QUALIFICATION_CTA` | EXCLUDE | `Students/COMMENTS/CTA/2017/June/...` | Exact CTA hierarchy component. | `test_explicit_non_cpa_qualifications_are_excluded` |
| `EXCLUDE_CATEGORY_STUDENT_ENGAGEMENT_WEBINARS` | EXCLUDE | `Students/STUDENT ENGAGEMENT WEBINARS/.../RECORDINGS/Recordings.zip` | Exact second-level branch avoids broad webinar/recording filename rules. | `test_known_heavy_category_is_excluded` |
| `EXCLUDE_CATEGORY_ENGAGEMENT_SEMINAR` | EXCLUDE | `Students/ENGAGEMENT SEMINAR/STUDENT ENGAGEMENT WEBINARS MARCH 2024.zip` | Exact second-level branch; seminar words elsewhere do not match. | `test_historical_category_rules` |
| `EXCLUDE_CATEGORY_SEMINAR_PRESENTATIONS` | EXCLUDE | `Students/seminar_presentations/...` | Exact second-level branch; presentation files under included exam branches are not broadly excluded. | `test_historical_category_rules` |
| `REVIEW_UNKNOWN_SCOPE` | REVIEW | Historical unqualified/direct branch references and the generated `Students/MISCELLANEOUS/...` fixture | Prevents uncertain records from being silently included or discarded. | `test_unknown_path_requires_review` |

## Reference counts used during rule recovery

The local catalogue inspected for Pass 3 contained 2,861 references, 2,860 unique URLs, one duplicate URL reference, 2,779 PDF references, 80 ZIP references, one JPG reference, and one DOC reference. These are validation observations, not copied production data.

The mature downloader selected the complete `Students/COMMENTS`, `Students/PAST PAPERS`, and `Students/SOLUTIONS` branches to avoid webinar/seminar archives. Pass 3 narrows that historical acquisition behavior further by requiring explicit CPA hierarchy evidence and by separately preserving CPA model material.

## Pass 3 historical validation

Validation identifier: `PASS3_HISTORICAL_LOCAL_20260826`.

The planner ran in memory against the local historical catalogue without writing artifacts, contacting ICPAU, or invoking the downloader:

- total references: 2,861
- unique source URLs: 2,860
- duplicate references: 1
- included references: 1,608
- excluded references: 1,246
- review references: 7
- unique included/download URLs: 1,608
- known size records: 0; no size was invented

Included categories were 635 question-paper references, 535 solution references, 383 comment references, and 55 model-material references.

Exclusions were 712 ATD, 18 ATC, 506 CTA, seven student-engagement webinar, two engagement-seminar, and one seminar-presentations references.

The seven unresolved historical paths remain `REVIEW_UNKNOWN_SCOPE` because their hierarchy does not explicitly identify a qualification:

- `Students/Comments/2017/June/ATD Examiners Reports.pdf`
- `Students/Comments/2017/June/CPA Reports June 2017.pdf`
- `Students/Comments/2017/June/CTA June 2017 reports.pdf`
- `Students/Comments/comments.zip`
- `Students/PAST PAPERS/142550.jpg`
- `Students/SOLUTIONS/Solutions.zip`
- `Students/Solutions/Solutions.zip`

Some filenames appear suggestive, but Pass 3 intentionally does not turn those filename hints into acquisition rules.
