# Downloader Migration — Pass 2

## Reference evidence

The behavioral reference is the mature `download_all_icpau_from_json.py` preserved at:

```text
ICPAU_RAG_Prep/freezes/20260826_193648_848458_POST_DEDUP/code/
```

The targeted authentication check in `ICPAU_RAG_Prep/scripts/check_icpau_targeted_recovery_auth.py` and `ICPAU_RAG_Prep/tests/test_downloader_url_encoding.py` also informed regression expectations. The reference workspace was read-only. No complete script, corpus file, run ledger, freeze, or bulk report was copied.

## Behavior-to-module mapping

| Reference behavior | Production module |
|---|---|
| `load_cookie` name/value checks | `authentication.parse_cookie_header`, redesigned for UI-supplied, memory-only values |
| `encode_url`, `normalize_url` | `url_encoding` |
| `validate_target_url`, `RestrictedRedirectHandler` | `url_encoding` |
| `read_head_tail`, `validate_file`, `sha256_file` | `file_validation` |
| existing-file validation and `download_one` | `downloader.download_file` |
| atomic `.part` manifest write | `run_ledger.write_run_ledger` |

Only behavior was migrated. The legacy monolithic orchestration, portal-tree traversal, extraction, reporting, and classification code was not copied.

## Cookie and authentication rules

The normal product workflow accepts a Cookie request-header value such as `name=value` or `name1=value1; name2=value2`. Syntax is validated before network use. The value stays in memory and is never placed in URLs, logs, exceptions, files, ledgers, environment templates, or Git configuration.

Authentication results distinguish `VALID`, `INVALID_FORMAT`, `AUTH_FAILED`, `NETWORK_ERROR`, and `PORTAL_ERROR`. HTTP 401/403 and recognizable login responses mean rejection. Connectivity failures do not mean a bad cookie. Automated tests use mocks only; live validation is always a deliberate manual action.

## URL regressions

Path and query are encoded independently. The path-safe set deliberately excludes ampersand and apostrophe:

- `Public Sector Accounting & Reporting.pdf` contains `%26` in its encoded path.
- Apostrophes become `%27`, avoiding the historical HTTP 400 response.
- Existing escapes such as `%26` remain escapes and do not become `%2526`.
- Query-string ampersands remain structural separators.

## Redirect boundary

Production source URLs and redirects must use HTTPS, the standard HTTPS port, no embedded credentials, and either `icpauportal.com` or `www.icpauportal.com`. Redirects between those two explicitly permitted portal hosts are allowed. Redirects to any other host, insecure scheme, non-standard port, or credential-bearing URL are blocked. Tests may inject a narrower local policy without weakening production defaults.

## Validation and outcomes

PDF validation rejects empty files, HTML masquerading as a PDF, missing `%PDF-` signatures, and missing `%%EOF` markers. ZIP validation opens the container and checks members without extraction. Successful downloads return their streamed byte count and SHA-256.

Structured outcomes include `DOWNLOADED_VALID`, `EXISTS_VALID`, `AUTH_FAILED`, `DOWNLOAD_FAILED`, `INVALID_CONTENT`, `ZERO_BYTE_RESPONSE`, and `NETWORK_ERROR`. An HTTP 200 response with zero bytes is explicitly a failure.

## Resume and safe-write semantics

An existing valid destination returns `EXISTS_VALID` without a network request. New bytes go to a sibling `.part` path. Validation happens before `os.replace` atomically promotes the temporary file. A failed response is removed and cannot replace the final path. An existing invalid path may be replaced only after a newly downloaded temporary file passes validation; if the attempt fails, the existing path survives unchanged.

Run ledgers are deterministic JSON Lines files intended for `<output-root>/_metadata/runs/`. They contain source and result metadata but cannot contain Cookie or authorization fields.

## Intentionally deferred to Pass 3

- portal catalogue traversal and whole-portal runs
- CPA inclusion and explicit non-CPA filtering
- UNKNOWN classification policy
- ZIP or recursive extraction
- corpus classification and Sieve logic
- deduplication
- historical question-paper correction logic
- collection preview/planning UI

