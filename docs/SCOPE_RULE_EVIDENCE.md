# Scope Rule Evidence

The rules below were derived read-only from `D:\PROJECT_FILES\SMART_BANK\dir_tree.json`, the frozen mature downloader’s `is_exam_material` branch-selection behavior, and its existing URL regression tests. The historical catalogue contains `Students/<branch>/...` hierarchy nodes with file fields `text`, `href`, and `color`.

All hierarchy labels are whitespace-normalized and case-insensitive, then compared as complete hierarchy components or complete student-branch labels. Pass 4A permits a filename qualification only at the start of a filename and only when an exact configured token is followed by end-of-name or a label separator (whitespace, underscore, hyphen, dot, or opening parenthesis). Loose and unanchored substring matching remains forbidden.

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
| `EXPLICIT_FILENAME_QUALIFICATION_CPA` | INCLUDE when category is included | `Students/Comments/2017/June/CPA Reports June 2017.pdf` | Applies only when hierarchy has no qualification. Start-anchored exact token and separator prevent `SCPart` or `Report CPA` matches. Hierarchy qualification has precedence. | `test_anchored_filename_qualification`, `test_embedded_or_unanchored_qualification_letters_do_not_classify`, `test_explicit_hierarchy_qualification_precedes_filename_qualification` |
| `EXPLICIT_FILENAME_QUALIFICATION_ATD` | EXCLUDE | `Students/Comments/2017/June/ATD Examiners Reports.pdf` | Same anchor/separator protection and hierarchy precedence. | `test_anchored_filename_qualification` |
| `EXPLICIT_FILENAME_QUALIFICATION_CTA` | EXCLUDE | `Students/Comments/2017/June/CTA June 2017 reports.pdf` | Same anchor/separator protection and hierarchy precedence. | `test_anchored_filename_qualification` |
| `INCLUDE_REQUIRED_MIXED_ARCHIVE` | INCLUDE | Three reviewed generic archive references in `reports/archive_scope_analysis.csv` | General archive model includes a mixed container only when at least one recognized CPA member lacks independent coverage. Evidence is recomputed from member counts; archive name is not the rule. | `test_general_archive_necessity_model`, `test_case_variant_solution_references_share_physical_archive_evidence` |
| `REVIEW_ARCHIVE_SCOPE` | REVIEW | Any archive assessment with unknown or unreconciled members | Incomplete archive evidence cannot be forced to a final decision. | `test_general_archive_necessity_model` |
| `EXCLUDE_NON_DOCUMENT_PORTAL_IMAGE` | EXCLUDE | `Students/PAST PAPERS/142550.jpg` | The existing 6,003-byte, 103 by 158 JPEG was confirmed by local metadata and human visual inspection to contain no meaningful examination/study document content. A checked-in evidence determination is required; `.jpg`/`.jpeg` alone never triggers the rule. Explicit target hierarchy evidence has precedence. | `test_confirmed_non_document_portal_image_is_excluded`, `test_image_extension_alone_is_not_sufficient_for_exclusion`, `test_ambiguous_image_remains_review`, `test_legitimate_image_like_target_evidence_is_not_excluded` |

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

## Pass 4A historical validation

Validation identifier: `PASS4A_HISTORICAL_LOCAL_20260827`.

Pass 4A used existing local evidence only. The three anchored qualification filenames resolved to CPA INCLUDE, ATD EXCLUDE, and CTA EXCLUDE. The three generic archive references resolved to INCLUDE because their mixed archives contain CPA members not fully represented by independently included source/member hashes. `Students/PAST PAPERS/142550.jpg` resolves to `EXCLUDE_NON_DOCUMENT_PORTAL_IMAGE`: deterministic metadata identifies a valid 6,003-byte, 103 by 158 JPEG, and direct human visual inspection confirms it contains no meaningful examination/study document content.

The resulting historical plan contains 2,861 references and 2,860 unique URLs: 1,612 INCLUDE, 1,249 EXCLUDE, and zero REVIEW. Relative to Pass 3, four records changed from REVIEW to INCLUDE and three changed from REVIEW to EXCLUDE. `COLLECTION_READY` is true, but collection execution remains unauthorized and the UI Start Collection control remains disabled.

Rule precedence is: explicit hierarchy qualification, then exact anchored filename qualification, then archive necessity evidence, then explicit non-document-image evidence, then unknown review. Exact excluded branch policy remains an independent higher-level category guard.
