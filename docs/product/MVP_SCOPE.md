# MVP scope and acceptance criteria

Status: approved by the user 2026-11-01 (plan revision 3); amended by explicit owner scope decision on 2026-12-07 moving `A3` (`.docx` extraction / ingestion) from mandatory Tier A MVP scope to **Tier B / post-MVP** for a future public release open to external collaboration; and further amended by explicit owner scope decision on 2026-12-14 closing `A13` (accessibility, High Contrast, High-DPI) at `f16a33d` while deferring `tr()` full UI string translatability / i18n (`A13`) and Linux `AppImage` packaging to **post-`0.1.0` / `1.1`**. This is the single authoritative scope file.
Requirement IDs (FR-*, TR-*, IR-*, AT-*) refer to the research baseline `<external-research-workspace>/ATLASti_Recon/06_specs/REQUIREMENTS_V0.1.md` and `INTEROPERABILITY_REQUIREMENTS.md`. That baseline is not edited from here; proposed changes to it are listed in §6.

## 1. Product
A local, offline, Spanish-first desktop application in which a researcher can:
1. create a project and import a text corpus;
2. organize documents into groups and give them typed attributes;
3. code exact text passages with a hierarchical codebook;
4. write analytic memos linked to their evidence;
5. retrieve and compare coded evidence;
6. reopen the project with every link intact;
7. export findings and a standard REFI-QDA package.

Target methods: interview and transcript analysis, thematic and content analysis, conjunctural analysis, case studies, critical discourse analysis, comparative document analysis.

## 2. Tiers
**Tier A — acceptance gate (all required for MVP acceptance)**
| # | Capability | Main requirements |
|---|---|---|
| A1 | Create, open and reopen a project. Autosave per command, backups + restore, integrity check on open, future schema version refused | FR-PRJ-001/002/003, TR-INT-001…004, TR-MIG-001…003 |
| A2 | Import several UTF-8 `.txt` and `.md` files at once. Markdown is source text: no rendering, no offset-changing transforms. BOM/EOL handling reported; invalid encoding rejected with an explanation | FR-DOC-001/002/003, FR-TXT-001…007 |
| ~~A3~~ *(deferred to Tier B / post-MVP, 2026-12-07)* | Moved out of mandatory Tier A MVP scope by explicit owner decision (2026-12-07) to **Tier B / post-MVP** for a future public release open to external collaboration (see Tier B below). Does not block MVP acceptance | FR-DOC-002, FR-DOC-005 (deferred), TR-ERR-002 |
| A4 | Read-only document viewer. Every character visible (placeholder for missing glyphs). Overlapping and nested quotations are distinguishable; clicking a position lists the quotations there; a quotations panel navigates between them | FR-TXT-006, FR-QUO-004 |
| A5 | Quotations: create from a selection, comment, delete. Zero-length rejected. Boundaries inside a grapheme cluster stored exactly and flagged | FR-QUO-001…006, TR-OFF-003/007 |
| A6 | Codes: create, rename, colour, description, **hierarchy** (move with cycle refusal), delete policy. Keyboard code picker; remove a coding | FR-COD-*, FR-HIER-*, FR-ATTR-*, FR-MULTI-001/002 |
| A7 | Document groups; typed document attributes (text, number, date, boolean) | FR-GRP-004 (raised), DES |
| A8 | Memos linked to documents, codes and quotations; navigation from memo to evidence in context | FR-MEMO-001/003 (raised) |
| A9 | Retrieval by code (with or without subcodes), document, document group and attribute; quotations in context; jump to the document | DES |
| A10 | Search, case- and accent-insensitive, keyword-in-context results with jump | TR-UNI-002, DES |
| A11 | Basic comparative retrieval: the same retrieval filtered per document group or attribute value, shown side by side or one after another | DES |
| A12 | Exports: quotations XLSX + CSV, codebook, memos with linked evidence (Markdown), **REFI-QDA text-subset export** (schema-valid, with report) | FR-RQP-001/002/004, IR-* (text subset) |
| A13 | Spanish UI (`A13` accessibility, keyboard/UIA, High Contrast & High-DPI closed `2026-12-14` at `f16a33d`); `tr()` string translatability / i18n deferred to post-`0.1.0` / `1.1` (`2026-12-14` owner amendment) | DES |
| A14 | Privacy contract items marked MVP in `docs/architecture/PRIVACY_SECURITY.md` | DES |
| A15 | Journeys J1–J3 (`docs/product/UX_WORKFLOWS.md`) completed through the GUI | — |

**Status note on A9 (informational; it changes neither the scope nor any acceptance criterion).** Retrieval by code with subcodes, the session-only filter by document, document group and attribute, and the quotation context (overview, **Ampliar contexto** window, jump to the document; Stage A9.3) are implemented. Stage A9.3 was accepted with explicit limitations (`docs/evidence/a9-3d/A93D_ACCEPTANCE.md`): the human-reported functional walkthrough passed, while screen-reader, high-contrast, 200 % scaling, small-display and several physical-input checks are not verified. The export of the shown (optionally filtered) retrieval (Stage A9.4) is implemented and was accepted with explicit limitations (`docs/evidence/a9-4/A94_EVIDENCE.md`, section K). **A9 as a whole is not complete** and is not accepted: still open are the retrieval as a tab over the centre area and the rest of the A9 acceptance. Comparative retrieval is A11.

**Status note on A12 and A3 (2026-12-07, informational except where recording the owner's explicit scope amendment).** Milestone `A12` (`M6 — Export`: stdlib XLSX tabular exports, Memo Markdown, KWIC & comparative exports, offline `Project.xsd` 1.0-validated REFI-QDA 1.0 `.qdpx` export, and UI integration) was formally accepted and closed on `2026-12-07` (`docs/evidence/a12-3/A123_EVIDENCE.md`). On the same date (`2026-12-07`), the owner explicitly moved `A3` (`.docx` extraction / ingestion) out of mandatory Tier A MVP scope to **Tier B / post-MVP** for a future public release open to external collaboration.

**Status note on A13 closure and `0.1.0` packaging scope amendment (2026-12-14).** Milestone `A13` (`A13.1` `e300dbb` -> `A13.2` `e077592` -> `A13.3` `f16a33d`: native 6-menu `QMenuBar`, Tab-trap removal & modal focus restoration, UIA semantics & content-free announcements, Windows High Contrast reactivity, and `PassThrough` High-DPI scaling across 100%–200%) was formally closed at `f16a33d` on `2026-12-14` after independent read-only audits and owner manual Windows 11 desktop QA sign-off (**High Contrast**, **200% DPI**, **Windows Narrator UIA verification PASS**; `docs/evidence/a13-1/A131_EVIDENCE.md`, `docs/evidence/a13-2/A132_EVIDENCE.md`, `docs/evidence/a13-3/A133_EVIDENCE.md`). On `2026-12-14`, by explicit owner scope amendment, `tr()` UI string translatability / i18n (`MVP_SCOPE.md` A13) and Linux `AppImage` packaging were deferred to **post-`0.1.0` / `1.1`**, while Windows `0.1.0` packaging (`A14.2`) targets `onedir` (`AspicioQDA-0.1.0-win64.zip`).

**Tier B — planned in MVP milestones or deferred to post-MVP / future updates; none blocks MVP acceptance**
- **`tr()` UI string translatability / i18n and Linux `AppImage` packaging (deferred from `0.1.0` to post-`0.1.0` / `1.1` by explicit owner decision on 2026-12-14):** `0.1.0` ships with the verified Spanish-first UI and targets Windows x64 `onedir` (`A14.2`); `QCoreApplication.translate()` / `tr()` string wrapping and Linux `AppImage` packaging are deferred to post-`0.1.0` / `1.1` and do not block `0.1.0` or MVP acceptance.
- **A3 — Basic `.docx` text extraction / ingestion (deferred from Tier A MVP to Tier B / post-MVP by explicit owner decision on 2026-12-07):** reliably extractable body text only, original file preserved, omitted content (images, comments, footnotes, tracked changes, fields, text boxes, etc.) reported per document (`FR-DOC-002`, `FR-DOC-005` narrowed, `TR-ERR-002`). Deferred from mandatory Tier A MVP scope for a future public release open to external collaboration; does not block MVP acceptance.
- Labelled coding margin (brackets with code names). Accepted as B because A4 keeps overlaps distinguishable and navigable.
- HTML evidence report.
- Code groups (FR-GRP-001…003). Code hierarchy stays in Tier A.
- Code × document-group count table with drill-down. May move to B if needed for an earlier release; A11 keeps basic comparison.
- Drag-and-drop coding; read-only open when the project is already open elsewhere.

**Tier C — optional**
- **M7 REFI-QDA import with fidelity report. High-priority optional milestone** for CIEP researchers migrating from ATLAS.ti. Scope: text documents, codes, hierarchy, quotations, codings, supported memos. It reports every unsupported entity, transformation, warning and possible loss, and never discards evidence silently. Representative authorized projects must validate it before institutional rollout.
- PDF text-layer extraction (licence screening required; AGPL libraries excluded).
- Explicit Windows-1252 import, in-vivo coding, creating a quotation from a search hit, inline evidence citations in memos, pseudonymized export, warning for cloud-sync folders, undo of the last delete, English translation.

**Tier D — post-MVP** (the architectural provision for each is in `docs/architecture/DATA_MODEL.md` §7)
- Editing text after coding; PDF/image/audio/video anchors; cases as entities.
- Co-occurrence and Boolean queries; networks and relation types; general undo.
- Local transcription, local LLMs, MCP access.
- Collaboration, plugins, statistics.

## 3. User journeys
Defined in `docs/product/UX_WORKFLOWS.md` §3: J1 interviews, J2 comparative case study, J3 political documents / CDA.

## 4. Acceptance criteria
The MVP is accepted only when **all** of the following pass. Database tests alone never close it.

**4.1 End-to-end scenario (GUI).** A deterministic synthetic Spanish corpus is generated by a test script and never changes:
- 4 interview transcripts: one CRLF, one with a UTF-8 BOM, one NFD-decomposed, one with emoji, ZWJ sequences and flags;
- 3 institutional documents (`.txt`/`.md`, including one ~200 KB and one `.md`; the original `.docx` fixture slot was deferred to Tier B / post-MVP alongside `A3` by explicit owner decision on 2026-12-07).

A person completes J1–J3 following a written checklist. Automated UI tests cover the same steps where the stack allows.

**4.2 Automated tests**
| Area | Test | Source |
|---|---|---|
| Persistence | Reopen equality: export before close = export after reopen | FR-PRJ-002 |
| Text fidelity | D1 = 81–115 and D2 = 116–156 on `Interview_D_unicode`; C1 = 81–131 and C2 = 132–189 on LF-canonical `Interview_C_crlf`; original bytes match the fixture SHA-256; exported text is canonical text exactly | AT-04, FR-DOC-002 |
| Unicode | The exp06b V1–V11 texts keep exact positions after their first non-NFC point; NFD stays NFD | FIND-069/083, FR-TXT-005 |
| Split clusters | F12 input selections (user-authored fixture): S1 65–69 (ends inside an e+U+0301 cluster) and S2 93–94 (first code point of a ZWJ sequence) stored exactly and flagged; S3 99–118 (control) stored, not flagged. The reference product misplaced S2/S3 to 69–71/69–74 on import (FIND-063/069); those post-import values are not expectations | AT-09, TR-OFF-007 |
| Overlap | Overlapping and nested quotations (F06 pattern) keep ranges and codings | FR-QUO-004 |
| Hierarchy | Move, cycle refusal, delete re-parents children | FR-HIER-002/003 |
| Cascades | Every row of the cascade audit (DATA_MODEL §4) | DES |
| Memos | Links survive reopen; navigation resolves | FR-MEMO-003 |
| Retrieval | Results equal an independent SQL oracle for random filter combinations | DES |
| Search | Accent-insensitive hits map to exact code-point ranges | TR-UNI-002 |
| Export | REFI package valid against Project.xsd 1.0 (`validate_xsd.java`) and checked by `inspect_qdpx.py` | AT-01, AT-07 |
| Integrity | Snapshot tampering, hash mismatch and dangling references are detected; a future schema is refused | TR-INT-003/004, TR-MIG-001 |
| Faults | Process kill during a command or export leaves the old or the new state (configuration per ADR-004) | TR-INT-002, TR-ERR-003 |
| Offsets | Property tests: widget↔code-point maps round-trip; agreement with the reference oracle | TR-OFF-005…008 |
| Privacy | E2E logs contain no corpus strings; E2E suite passes with networking disabled | PRIVACY_SECURITY |
| M7 only | AT-02, AT-03, AT-11, AT-12 + count reconciliation (imported + reported = elements in the file) | IR-RT-001, IR-RPT-001/002 |

## 5. Explicitly excluded from the MVP
Text editing after coding, media and PDF-region anchors, networks, co-occurrence and Boolean queries, cloud and collaboration, AI features, plugins, statistics, encryption at rest (the MVP says so explicitly, see PRIVACY_SECURITY).

## 6. Proposed deltas to the research requirements baseline (for the research workspace; not applied here)
| Requirement | Proposed change | Reason |
|---|---|---|
| FR-QUO-002, TR-ENT-002 | Allow a stored `text_snapshot` as a verification copy; the derived text stays authoritative | Cheap corruption check (ADR-002) |
| FR-GRP-004 | Could → Must for document groups | Corpus organization and comparison (A7, A11) |
| FR-GRP-001…003 | Must → Tier B for code groups | Accepted scope change 2026-11-01 |
| FR-MEMO-003 | Could → Must | Evidence traceability (A8) |
| FR-DOC-005 | DOCX plain-text extraction deferred from mandatory Tier A MVP to Tier B / post-MVP (2026-12-07 owner decision for a future public release open to external collaboration); other binary types stay out | A3 (Tier B / post-MVP) |
| §5 out of scope | Search, retrieval and typed document attributes move into scope | A7, A9, A10 |
| new | `.md` import as plain source text | A2 |
