# Development History

This production-oriented package is derived from lessons in an existing development and forensic workspace, `ICPAU_RAG_Prep`. That workspace remains reference-only.

Pass 1 created a clean package skeleton and one-command local application. It was committed separately as `c2a206c` before downloader migration began. Historical acquisition runs, freezes, downloaded ICPAU corpus files, archives, partial downloads, bulk reports, and other generated material were intentionally not copied.

Pass 2 migrates only the proven authentication boundary and low-level downloader behavior into modular production services. Catalogue traversal, qualification filtering, extraction, corpus classification, Sieve logic, deduplication, and historical question-paper corrections remain outside this pass.

Pass 3 adds an offline catalogue parser, explicit acquisition-scope classifier, duplicate-aware planner, deterministic external artifacts, and UI collection preview. Rules were recovered from the historical local catalogue and mature branch-selection behavior. The large catalogue remained read-only outside Git; the repository contains only a ten-reference generated fixture.

Pass 3 deliberately does not migrate Sieve logic or historical collection corrections. Those operations interpreted or repaired a previously acquired corpus and are not acquisition-scope rules.

Pass 8 migrates the proven syllabus-sensitive identity, canonical-sitting, multipart-component, companion-relationship, asset-selection, and review-queue concepts into a clean deterministic structured layer. Historical final authorities remain read-only regression oracles and are not runtime inputs. The production package contains the portable syllabus registry, while document-specific evidence can be supplied through collection-local SHA-256/inventory-ID override ledgers. The full question-bank UI remains future work.

Pass 9 exposes that structured layer through a local Question Bank interface. It adds no UI-side identity rules: collection selection, filters, logical-exam grouping, preferred/audit asset views, review display, and safe PDF resolution all consume `QuestionBankService`. Normal collection now performs the STRUCTURE phase after inventory, while manual build/rebuild remains available for an existing completed collection. Derived-index promotion is atomic and source corpus files remain unchanged.
