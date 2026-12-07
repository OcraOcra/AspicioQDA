# Implementation roadmap

Status: approved direction (2026-11-01); updated 2026-12-07 to record Milestone `A12` (`M6 — Export`) completion & owner acceptance (`OcraOcra/a12-3`, `2ee2ffe` → `d6f377e` → `dcfa4a0` + closeout) and the owner's explicit scope decision moving `A3` (`.docx` ingestion) out of mandatory Tier A MVP scope to **Tier B / post-MVP** for a future public release open to external collaboration. The scope behind each milestone is in `docs/product/MVP_SCOPE.md`. There are no dates.
Rules for every milestone:
- it delivers something executable and testable;
- earlier acceptance tests stay green;
- schema changes are forward migrations behind a backup;
- rollback = revert the change set (the production repository is not initialized yet).

| M | Delivers | Acceptance | Main risks → mitigation |
|---|---|---|---|
| **M0** | Stack feasibility spikes S1–S5 and the SQLite configuration spike S6 (`M0_SPIKES.md`) | Measured results recorded; ADR-001 and the A5b part of ADR-004 proposed for **user review** | Spikes grow into prototypes → per-spike time boxes, identical minimal scope |
| **M1** | Walking skeleton:<br>- create project, import `.txt`/`.md`<br>- read-only viewer<br>- select → quotation → code → coding<br>- quotations panel, close/reopen<br>- schema v1 + migration runner, integrity checker, online backup, advisory lock file<br>- CI with lint/type/tests, installer smoke build | Text-fidelity, Unicode, split-cluster and reopen tests (MVP_SCOPE §4.2); fault tests derived from S6 | Offset-mapping bugs → property tests written first |
| **M2** | Code hierarchy (move, cycle refusal, delete policy), colours, descriptions, `Ctrl+K` picker, overlap rendering + click-to-list, remove coding, quotation delete policy, i18n wrapping of all strings | Hierarchy and cascade-audit tests; GUI checklist for coding | Overlap rendering at scale → reuse the S2 findings |
| **M3** | Multi-document import, document groups, typed attributes, encoding-error handling *(Note: `A3` **DOCX text extraction with omission report** was moved out of mandatory Tier A MVP scope to **Tier B / post-MVP** by explicit owner decision on 2026-12-07 for a future public release open to external collaboration)* | Attribute validation; encoding-error handling *(DOCX extraction determinism & omission report deferred to Tier B / post-MVP with `A3`)* | Encoding and metadata integrity *(DOCX edge cases → report, never guess, deferred with `A3`)* |
| **M4** | Memos, memo links, evidence navigation, comments | Links survive reopen; navigation resolves | Comment vs memo confusion → fixed glossary (UX_WORKFLOWS §4) |
| **M5** | Retrieval with filters, quotations in context, accent-insensitive search, comparative retrieval | Results equal the SQL oracle; search hits map to exact ranges | Search speed → measure before optimizing (FTS5 only if needed) |
| **M6** | Exports (`A12` / `M6 — Export`: XLSX, CSV, codebook, memo Markdown, KWIC & comparative exports, **REFI-QDA 1.0 `.qdpx` text-subset export** — **COMPLETED & owner-accepted 2026-12-07** on `OcraOcra/a12-3`, stack `2ee2ffe` → `d6f377e` → `dcfa4a0` + closeout, `8/8 PASS` manual Windows desktop QA; see `docs/evidence/a12-3/A123_EVIDENCE.md`), plus remaining M6 closure items: backup/restore UI → **MVP acceptance** | Independent checkers + offline local `Project.xsd` 1.0 (`A12` verified); J1–J3 E2E through the GUI; privacy tests | XSD redistribution (OQ-18) → tests use local `docs/research-baseline/Project.xsd` (verified in `A12.2`) |
| **M7** | REFI-QDA import + fidelity report + import archive (Tier C, high priority) | AT-02, AT-03, AT-11, AT-12; count reconciliation | Vendor quirks → report every transformation |

Tier B / post-MVP items (coding margin, HTML report, code groups, count table, drag-and-drop, read-only open, plus **`A3` `.docx` text extraction / ingestion**, deferred from mandatory Tier A MVP scope to Tier B / post-MVP by explicit owner decision on 2026-12-07 for a future public release open to external collaboration) are scheduled inside M2–M6 as capacity allows or post-MVP. None blocks MVP acceptance.

**Licence compliance (planning, applies: ADR-001 was accepted on 2026-11-03 with Qt/PySide6; M1 still needs the user's separate authorization):** `LGPL_COMPLIANCE_CHECKLIST.md`. M1 builds the per-file inventory, the versioned Qt allowlist and the onedir-only rule into CI (QtNetwork/TLS excluded initially where feasible, which is not proof of offline operation: that is verified separately); M2 adds notices, the About → Licences screen, the replacement instructions and test, and the source offer/mirror. **No public distribution before the checklist's release verification (§5) is complete and recorded.** The audit of the exact modules is in `AspicioQDA_spikes/m0b/LGPL_LICENCE_AUDIT.md`.

**Before institutional rollout** (outside the MVP gate):
- validate M7 on representative authorized projects;
- close the legal review (`ATLASti_Recon/00_admin/legal-review.md`);
- check name and trademark;
- set up code signing for installers.
