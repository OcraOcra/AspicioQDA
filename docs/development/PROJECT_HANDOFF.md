# AspicioQDA: project handoff and cross-agent continuity

Purpose: let a new session of any repository-capable agent (or a person) resume AspicioQDA without the previous chat history. This file is an **index and a status snapshot**. It is a navigational and historical snapshot, **not an independent requirements authority**: it defines no requirement and does not replace the documents it links to. Each kind of question has its own authority (section 2, "Source-of-truth hierarchy"). When this file disagrees with the source that is authoritative for that question, or when two sources disagree, the disagreement is reported (section 9) and not silently resolved.

Snapshot status: **point in time** (section 3). Always verify the real Git state before relying on any value here.

## 1. Project overview

AspicioQDA (provisional name) is an independent, local-first, Spanish-first Windows desktop application for qualitative data analysis (QDA) of text corpora, intended for academic research (interview analysis, thematic and content analysis, case studies, critical discourse analysis, comparative document analysis). It is not derived from any other QDA product. Identity and independence rules: `CLAUDE.md`.

- **Platform and operation:** Windows desktop, one SQLite file per project, fully offline (no network code, telemetry or automatic transmission). Contract: `docs/architecture/PRIVACY_SECURITY.md`.
- **Stack (ADR-001, accepted):** Python 3.15 only (`requires-python = ">=3.15,<3.16"`; validated runtime 3.15.2 with SQLite 3.53.4), PySide6-Essentials / shiboken6 6.12.0, `regex` 2026.9.29 for grapheme segmentation. Exact pins: `pyproject.toml`, `requirements/runtime.txt`, `requirements/dev.txt`. Runtime changes need re-validation (ADR-001 runtime amendment, ADR-004).
- **Scope and acceptance:** `docs/product/MVP_SCOPE.md` (Tier A capabilities A1 to A15, user journeys J1 to J3, acceptance criteria in section 4). MVP acceptance requires all of Tier A; none of it has been accepted as a whole.

### Implemented, from the source tree (`src/aspicioqda`), not from plans

| Area | Observed state |
|---|---|
| Project file | Create/open/reopen; schema v3; explicit consent-based v1 → v2 → v3 and v2 → v3 migrations; versioned integrity checks (`check_full_v1`–`check_full_v3`); verified backups; advisory lock; crash recovery (allow-listed runtimes only). **No restore function in the application** and no restore UI (`docs/architecture/DATA_MODEL.md`, `docs/evidence/a7-5/A75_CLOSEOUT.md`) |
| Import | UTF-8 `.txt` / `.md` documents (`app/commands.py: import_text_document`; the window's dialog accepts one file at a time). **No DOCX extraction** (`source_format=docx` exists only as a stored value in the schema) |
| Viewer, coding | Read-only document viewer, quotations from selections, code hierarchy, apply/remove coding, quotation comments (`edit_quotation_comment`, A8.2/A8.3), codebook export, coded-quotation export (Markdown, CSV, text) |
| Organisation | Document groups and typed attributes (A7); document-list filter by group/attribute (A7.6) |
| Retrieval (A9, formally closed) | Retrieval by code with/without subcodes in a **single centre retrieval tab** (`center_tabs`) alongside the document viewer (A9.6); session-only filter by document, group and attribute; named summary and accessible details (A9.5); quotation context overview and **Ampliar contexto** window with exact Unicode clipboard copy (Windows, A9.3e); historical-revision refusal on Enter/double-click (C6); export of the shown retrieval (CSV, Markdown, text, A9.4). Accepted with explicit limitations ([A9 closeout](../evidence/a9-close/A9_CLOSEOUT.md)) |
| Memos (M4 / A8, complete) | Schema v3 (`memo`, `memo_link` with `ON DELETE CASCADE` on `memo_id` and `ON DELETE RESTRICT` on `document_id`/`quotation_id`/`code_id`; 7 indexes; `check_full_v3`) and chained migrations (A8.1); transactional memo CRUD, linking/unlinking, ID-based evidence navigation (`resolve_memo_evidence`, including read-only historical quotation context), and differentiated quotation comments (`edit_quotation_comment`, A8.2); non-closable central **Memos** tab (index `2` in `center_tabs`), **`Ctrl+M`** shortcut, verbatim editor with unsaved-changes guard, bidirectional contextual memo dialogs, and **Comentario de la cita...** dialog (A8.3). Accepted with explicit limitations ([A8.3 evidence](../evidence/a8-3/A83_EVIDENCE.md)) |
| Search & KWIC (M5 / A10, complete) | Pure domain search model and literal NFD+`Mn` Unicode folding view with exact code-point mapping and lazy grapheme-aligned KWIC (`domain/search.py`, `text/search.py`, A10.1); schema v3 preserved (empirical `@pytest.mark.large` timings confirmed FTS5 is not needed), chunked current-revision readers (`QUERY_CHUNK = 400`), bounded session-owned LRU folded-view cache (`MAX_SEARCH_CACHE_CP = 16_000_000`), and single-read full-corpus search service with `RetrievalFilter` scope (`app/search.py`, A10.2); non-closable central **Búsqueda** tab (index `3` in `center_tabs`), `Ctrl+Shift+F` / `Ctrl+F` shortcuts, 5-column KWIC table, session-only `Alcance…` scope filter, `Cargar más…` pagination, and fail-closed jump-to-offset via `PositionMap.range_to_u16` with one-click quotation creation (A10.3). Accepted with explicit limitations ([A10.3 evidence](../evidence/a10-3/A103_EVIDENCE.md)) |
| Comparative retrieval (M5 / A11, complete) | Pure domain comparative model and canonical value validation (`domain/comparative.py`, `2..20` slices, pure slice comparison without nested `RetrievalFilter`, explicit `Sin valor` for attributes and no synthetic `"Sin grupo"` for groups, A11.1); schema v3 preserved, single-read constant-SQL comparative retrieval service (`app/comparative.py`) with exact overlap transparency (zero silent deduplication), independent read-only SQL oracle campaigns, and `@pytest.mark.large` verification (A11.2); non-closable central **Comparación** tab (index `4` in `center_tabs`, completing 5 non-closable central tabs: `Documento`, `Citas codificadas`, `Memos`, `Búsqueda`, `Comparación`), `Ctrl+Shift+R` shortcut, compact `Comparar` button on `memos_bar`, `Comparar código…` on `Códigos` context menu, pure-UI `ComparisonDialog`, `ComparisonPanel` with instant in-memory `Lado a lado` / `Uno tras otro` toggle, exact ID-based quotation jump, decoupled modal `ContextDialog` with modal focus restoration, and live reconciliation/invalidation with zero unfiltered fallback (A11.3). Accepted with explicit limitations ([A11.3 evidence](../evidence/a11-3/A113_EVIDENCE.md)) |
| Not found in `src/` | XLSX, KWIC export, memo Markdown export and REFI-QDA export/import (A12/M6), backup restore UI, delete-document / delete-quotation / delete-code commands, `Ctrl+K`/`Ctrl+Q` shortcuts described in `docs/product/UX_WORKFLOWS.md` section 2 (D5: `Ctrl+M` is implemented in A8.3; `Ctrl+K`/`Ctrl+Q` remain an open A5/A6 gap) |

Maturity: a working M1 "walking skeleton" extended through A7, formally closed A9 (accepted with explicit limitations in `docs/evidence/a9-close/A9_CLOSEOUT.md`), completed Milestone M4 / A8 Memos (schema v3, accepted with explicit limitations in `docs/evidence/a8-3/A83_EVIDENCE.md`), completed Milestone `A10` Search & KWIC (ROADMAP M5, schema v3 preserved, accepted with explicit limitations in `docs/evidence/a10-3/A103_EVIDENCE.md`), and completed Milestone `A11` Comparative retrieval (completing ROADMAP M5, schema v3 preserved, accepted with explicit limitations in `docs/evidence/a11-3/A113_EVIDENCE.md`). There is no CI configuration, packaging or installer in the repository, and no public distribution is allowed before the LGPL checklist (`docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md`, ROADMAP) is complete.

## 2. Architecture and integrity principles

The technical definitions live in the linked documents; this is only a pointer list. Do not paraphrase them into code or tests.

| Topic | Rule in one line | Authority |
|---|---|---|
| Modules | `ui -> interchange -> app -> (text | storage) -> domain`; Qt only in `ui`; `sqlite3` only in `storage`; `regex` only in `src/aspicioqda/text/graphemes.py`; no network modules. Enforced by import-linter (8 contracts) and the source scan in `tools/check.py` | `docs/architecture/ARCHITECTURE.md` section 2, `pyproject.toml` |
| Mutation | Every mutation is an application command: one transaction through the single writer connection (`BEGIN IMMEDIATE`); typed errors; destructive or bulk commands take a verified backup first | `docs/architecture/ARCHITECTURE.md` section 3, ADR-004, `docs/architecture/DATA_MODEL.md` |
| Threads | Qt widgets live on the GUI thread; **one worker thread (`ui/worker.py: SessionWorker`) owns the `ProjectSession`**. The GUI sends immutable requests and receives immutable DTO replies. Per-panel request sequences implement strict latest-request-wins | ADR-001 (architecture note), `src/aspicioqda/ui/worker.py` docstring, `docs/architecture/ARCHITECTURE.md` (Stage 6b.2, A7.4, A7.6, A9.2) |
| Unicode | Anchors are code points, `[start, end)`, bound to a revision id and text hash; no bare integer pair crosses a module boundary; no normalization of stored text; non-representable conversions return an explicit result, never rounded; split-cluster boundaries stored exactly and flagged | `docs/architecture/UNICODE_CONTRACT.md`, ADR-002, ADR-003 |
| Data preservation | No side-effect deletion of quotations, source bytes or memos; original bytes kept (ADR-007); revisions immutable (ADR-005) | `docs/architecture/DATA_MODEL.md` (cascade audit), ADR-005/006/007 |
| Exports | Every import/export reports what it transformed, skipped or lost; written to a partial file then renamed, never overwriting, never into backup/recovery folders; CSV formula guard; content-bearing, so the UI says so | `docs/architecture/ARCHITECTURE.md` section 5, `docs/architecture/PRIVACY_SECURITY.md` P4/P6 |
| Privacy | Offline; logs content-free (ids, counts, codes); no encryption at rest in the MVP (stated plainly) | `docs/architecture/PRIVACY_SECURITY.md` |
| Fixtures | Research fixtures enter only through `docs/research-baseline/` with SHA-256 hashes; all other test data is synthetic and user-authored | `CLAUDE.md`, `docs/research-baseline/MANIFEST.sha256` |

### Source-of-truth hierarchy

Precedence among the project's own rules is defined by `CLAUDE.md` and is not changed here: `CLAUDE.md` itself, then accepted ADRs (an accepted ADR wins over any other text; a *Proposed* ADR is not a decision), then the one topic document per subject named in its table. This handoff adds no authority to that order. It only records which kind of source answers which kind of question:

| Question | Authoritative source |
|---|---|
| Engineering rules, what needs the user's approval | `CLAUDE.md` |
| Intended technical requirements and decisions | Accepted ADRs (`docs/decisions/ADR-001` to `ADR-007`; all seven are Accepted), then the topic contracts: `docs/product/MVP_SCOPE.md`, `docs/product/UX_WORKFLOWS.md`, `docs/architecture/ARCHITECTURE.md`, `docs/architecture/DATA_MODEL.md`, `docs/architecture/UNICODE_CONTRACT.md`, `docs/architecture/PRIVACY_SECURITY.md`, `docs/roadmap/ROADMAP.md` |
| What was verified, audited and accepted, and when (historical) | Accepted evidence records under `docs/evidence/`. They are append-style: earlier sections are kept as history when later sections correct them (for example `docs/evidence/a9-4/A94_EVIDENCE.md` sections J and K; `docs/evidence/stage-6a/STAGE6A_EVIDENCE.md` section 13) |
| What the program actually does now | Current source code and tests |
| Where things are and what the state was at handoff time | This handoff (navigational and historical snapshot only) |

Evidence is not a requirement, and source behaviour is not a requirement either: a requirement is changed only through the documents in the second row, with the user's approval where `CLAUDE.md` demands it. If any two of these disagree (for example a topic document and the source, or a topic document and accepted evidence), **report the contradiction to the human; do not pick the convenient reading.** Section 9 lists the known ones.

## 3. Verified baselines

### M5 / A11 (Comparative retrieval) completion snapshot (2026-12-06, `A11.1`–`A11.3`)

| Item | Value |
|---|---|
| Branch | `OcraOcra/a11-3` |
| Committed HEAD at implementation completion | `884f08862b6f21d7b71733d040fa914e968505bc` (`884f088`, "feat(ui): add comparative retrieval tab, dialog, panel, and native Windows verification (A11.3)"), descending from `A11.2` (`a33ccc372cf1fe9b2567a15ceb806712d3955772` / `a33ccc3`) and `A11.1` (`edf764a2150d920cae26b48af7e95177dc63b25d` / `edf764a`), descending from `be30c23` (`be30c23071d4e01dcfe8946e71d74c1518db83e3`, A10 closeout), followed by this authorized closeout commit on `OcraOcra/a11-3` |
| Schema version & query profile | **Schema v3 preserved** (no migration, zero write transactions; single-read constant-SQL retrieval independent of slice count `K = 2..20` with in-memory partitioning; empirical `@pytest.mark.large` median ~238–266 ms across 20 overlapping groups / 13,764 slice-sum quotations on the 300-document dispersed world; [A11.2 evidence](../evidence/a11-2/A112_EVIDENCE.md) §3.2) |
| Central workspace tabs | 5 non-closable tabs in `center_tabs`: `Documento` [0], `Citas codificadas` [1], `Memos` [2], `Búsqueda` [3], `Comparación` [4] |
| Latest formally owner-accepted increment | **Milestone `A11` (Comparative retrieval)** complete (`A11.1`, `A11.2`, `A11.3`; **ROADMAP M5 complete** alongside closed `A9` and completed `A10`), **ACCEPT WITH EXPLICIT LIMITATIONS** after independent read-only audit (`Aspicio-Auditor`: `APPROVE` on all 3 increments; `A11.3`: 0 blocking findings, 0 observations) and formal owner manual native Windows desktop QA (`6/6 PASS` on 2026-12-06; [A11.3 evidence](../evidence/a11-3/A113_EVIDENCE.md)) |
| Full gate on A11.3 completion tree (`tools/check.py`) | Exit 0, **8/8 PASS**: source scan, research baseline, `ruff format` (319 files), `ruff check`, `mypy` (233 source files), `import-linter` (115 files, 681 dependencies; 8 kept, 0 broken), `pytest -m "not large"` (**3729 passed, 5 skipped**), `pytest -m large` (**95 passed**) |
| Native Windows `tests/ui` | Focused `tests/ui/test_ui_a113_comparison.py`: **10/10 PASS** (native `MainWindow` minimum geometry **`479 x 545`** across all 5 central tabs, 2 splitters, `BUSY["LoadComparativeRetrieval"]` = 114 px <= 181 px). Whole-directory native Windows `tests/ui`: **1001 passed, 12 intentional skips, 1 external failure** (pre-existing `tests/ui/test_ui_a93c2b3_expanded_context.py::test_the_text_has_the_focus_and_the_keyboard_reads_selects_and_copies_it` blocked by host Win32 `OpenClipboard(0)` `ERROR_ACCESS_DENIED`, while passing offscreen in `tools/check.py` and verified interactively in the owner's `6/6 PASS` manual desktop QA) |

### M5 / A10 (Search & KWIC) completion snapshot (2026-12-03, `A10.1`–`A10.3`)

| Item | Value |
|---|---|
| Branch | `OcraOcra/a10-3` |
| Committed HEAD at implementation completion | `6c53fec7417513d94e8631859b07fc33c2dabd4c` (`6c53fec`, "feat(ui): add central Search & KWIC tab, jump-to-offset, and Windows QA (A10.3)"), descending from `A10.2` (`0c2232c7d594fadf16473a201e72925a49da00be` / `0c2232c`) and `A10.1` (`bf1e0a5bb78c58be278437d75b85d10ddab22991` / `bf1e0a5`), descending from `cfd4647` (`cfd4647fe78c62d521e6938da4cf7626197feec7`), followed by this authorized closeout commit on `OcraOcra/a10-3` |
| Schema version & FTS5 decision | **Schema v3 preserved** (no migration; empirical `@pytest.mark.large` measurements confirmed FTS5 is not needed: 93.2 ms cold / 77.4 ms warm / 36.0 ms scoped warm across 450 documents, and 1413.8 ms cold / 689.3–729.3 ms warm across the ~2.9M-CP stress corpus; [A10.2 evidence](../evidence/a10-2/A102_EVIDENCE.md) §3) |
| Central workspace tabs | 4 non-closable tabs in `center_tabs`: `Documento` [0], `Citas codificadas` [1], `Memos` [2], `Búsqueda` [3] |
| Latest formally owner-accepted increment | **Milestone `A10` (Search & KWIC)** complete (`A10.1`, `A10.2`, `A10.3`), **ACCEPT WITH EXPLICIT LIMITATIONS** after independent read-only audit (`Aspicio-Auditor`: `APPROVE` on all 3 increments) and owner manual native Windows desktop QA (`5/5 PASS` on 2026-12-03; [A10.3 evidence](../evidence/a10-3/A103_EVIDENCE.md)) |
| Full gate on A10.3 completion tree (`tools/check.py`) | Exit 0, **8/8 PASS**: source scan, research baseline, `ruff format` (308 files), `ruff check`, `mypy` (225 source files), `import-linter` (111 files, 638 dependencies; 8 kept, 0 broken), `pytest -m "not large"` (**3542 selected, PASS**), `pytest -m large` (**88 passed**) |
| Whole-directory native Windows `tests/ui` | Exit 0: **992 passed, 12 skipped** (intentional `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` guards; native `MainWindow` minimum geometry **`479 x 545`**) |

### M4 / A8 (Memos) completion snapshot (2026-12-02, `A8.1`–`A8.3`)

| Item | Value |
|---|---|
| Branch | `m1/a8` |
| Committed HEAD at completion | `9fe44d9535fc27c96e201c66ecfbe9574b75fe44` (`9fe44d9`, "feat(ui): add memos surface, Ctrl+M shortcut, evidence links and quote comments (A8.3)"), descending from `A8.2` (`5888bcce6f05368e9a383b7716d69525d93163ed` / `5888bcc`) and `A8.1` (`bcdab0738bd845d21236d5fbe691c07ee11b5c9b` / `bcdab07`), branched from `dac9b53` |
| Schema version | **Schema v3** (`CURRENT_SCHEMA_VERSION = 3`; additive `SCHEMA_V3_STEP` with `memo`, `memo_link` and 7 indexes; chained migrations `1 → 2 → 3` and `2 → 3`; `check_full_v3`) |
| Latest formally owner-accepted increment | **Milestone M4 / A8 (Memos)** complete (`A8.1`, `A8.2`, `A8.3`), **ACCEPT WITH EXPLICIT LIMITATIONS** after independent read-only audit (**APROBADO LIMPIO**, zero findings) and owner manual native Windows desktop QA (6/6 checks PASS on 2026-12-02; [A8.3 evidence](../evidence/a8-3/A83_EVIDENCE.md)) |
| Full gate on completion tree (`tools/check.py`) | Exit 0, **8/8 PASS**: source scan, research baseline, `ruff format` (295 files), `ruff check`, `mypy` (215 source files), `import-linter` (106 files, 595 dependencies; 8 kept, 0 broken), `pytest -m "not large"` (**3370 passed, 5 skipped, 85 deselected**), `pytest -m large` (**85 passed**) |
| Whole-directory native Windows `tests/ui` | Exit 0: **982 passed, 12 skipped** (intentional `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` guards; native `MainWindow` minimum geometry `479 x 545`) |

### A9 formal closure snapshot (2026-12-01, `A9-close`)

| Item | Value |
|---|---|
| Branch | `m1/a9` |
| Committed HEAD at closure | `dbf3759dcbab7cf49ce2ec3c1bf2dd79c2de264c` ("test(ui): add C6 historical-revision test and close A9"), descending from A9.6 (`0b26eeb8d92249c363941254478756e406e2342e`) |
| Latest formally owner-accepted increment | **A9-close** (Milestone **A9** formally closed), **ACCEPT WITH EXPLICIT LIMITATIONS** ([A9 closeout](../evidence/a9-close/A9_CLOSEOUT.md)) |
| Full gate on closure tree (`tools/check.py`) | Exit 0, 8/8 PASS: source scan, research baseline, `ruff format` (282 `.py`/`.md` files prior to adding `A9_CLOSEOUT.md`; 283 files afterwards), `ruff check`, `mypy` (205 files), `import-linter` (8 kept, 0 broken), `pytest -m "not large"` (**3229 passed, 5 skipped, 85 deselected**), `pytest -m large` (**85 passed**) |
| Whole-directory native Windows `tests/ui` | Exit 0: **967 passed, 12 skipped** (intentional `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` guards) |
| Closing checklist | **C1 to C12 all `MET`** ([A9 closing checklist](../evidence/a9-close/A9_CLOSING_CHECKLIST.md)) |

### Historical A9.5 acceptance snapshot (2026-11-25, before the local closure commit)

| Item | Value |
|---|---|
| Branch | `m1/a9` |
| Committed HEAD | `3c5f3123aa60dac9b192d11a00ed708a3827f531` ("docs: add cross-agent project handoff and reconcile A9 status"). This commit predates the A9.5 implementation. |
| Latest formally owner-accepted functional increment | A9.5, **ACCEPT WITH EXPLICIT LIMITATIONS**. [Formal owner acceptance](../evidence/a9-5/A95_EVIDENCE.md#formal-owner-acceptance-2026-11-25) |
| Working tree and staging | At acceptance, the A9.5 implementation, tests and documentation were in the working tree and the index was empty. The repository-state note in the acceptance evidence records this same pre-commit snapshot. |
| Wider milestone | **A9 remains open.** No subsequent development increment has been authorized through this acceptance. |

### Original handoff snapshot (2026-11-23)

| Item | Value (verified when this file was written) |
|---|---|
| Date | 2026-11-23 |
| Branch | `m1/a9` |
| HEAD | `78e26e15acb9e8d8aa3a92baada90c9a3aaf323d` ("A9.4: export filtered coded-quotation retrieval") |
| Latest accepted increment | A9.4, **accepted with explicit limitations** (`docs/evidence/a9-4/A94_EVIDENCE.md` section K) |
| Working tree | Clean (`git status --short` empty) before this file was created |
| Pushed? | **No evidence of a push.** Local remote-tracking refs exist only for `origin/main`, `origin/m1/stage-1`, `origin/m1/stage-2`, `origin/m1/stage-2a`; `m1/a9` has none. Checked with `git branch -r` only; no network contact was made, so the remote itself was not queried |
| Last complete green full gate | `4cbe833` (A9.3c3.4): 3030 passed, 5 skipped, 85 `large` passed, 8 import contracts kept (`docs/evidence/a9-3c3-4/A93C34_EVIDENCE.md` section 12). **Not re-run since**; A9.3e and A9.4 have no clean single-process full-gate run (section 8) |

All recorded snapshots are **point-in-time references** preserving the committed M5/A11, M5/A10, M4/A8, A9-close, A9.5, and A9.4 baselines. The accepted-increment record changes under the maintenance policy (section 11). A new agent must always inspect the actual current state using `git branch --show-current`, `git rev-parse HEAD` and `git status --porcelain=v1`. Use `git log` from the relevant snapshot to identify authorised commits that have advanced HEAD. Report **unexpected** differences (an unexplained dirty tree, another branch, unaccounted-for commits, rewritten or missing history) to the human before work continues. Branches `m1/stage-*`, `m1/a7`, `m1/highlight-experiment`, `m1/a9`, `m1/a8`, `OcraOcra/a10-3` are earlier lines of work. `m1/a9` descends from `m1/a7` (`ab8bc04`), `m1/a8` descends from `m1/a9` (`dac9b53`), `OcraOcra/a10-3` descends from `cfd4647` via `bf1e0a5` (`A10.1`), `0c2232c` (`A10.2`), `6c53fec` (`A10.3`), and `be30c23` (A10 closeout), and `OcraOcra/a11-3` descends from `be30c23` via `edf764a` (`A11.1`), `a33ccc3` (`A11.2`), and `884f088` (`A11.3`).

## 4. Accepted development history

**Vocabulary matters.** Evidence files use their own status words. "Implemented and verified" (the implementer's own runs) is **not** the same as "accepted". Formal acceptance below means the evidence file records an independent audit verdict and/or a human decision. A passing test is never acceptance by itself.

### 4.1 Formally accepted (per evidence)

| Increment | Commit | Status as recorded | Evidence | Material accepted limitations |
|---|---|---|---|---|
| A9.3 (a to c3.4, closed by d) | closure `56b1322` | **ACCEPT WITH EXPLICIT LIMITATIONS** (A9.3 only); 12 human-reported functional items passed | `docs/evidence/a9-3d/A93D_ACCEPTANCE.md` | Section 7 of this file (decisions A to E; NOT VERIFIED list) |
| A9.3e Exact Unicode clipboard copy | `e5a4004` | Independent audit: **ACCEPT WITH EXPLICIT LIMITATIONS**. The file itself says final acceptance rests with the audit and the user and records no separate human acceptance statement | `docs/evidence/a9-3e/A93E_EVIDENCE.md` | Native Win32 state after a refused copy and the `mime.clear()` fallback not measured; no clean full gate; human key presses not run |
| A9.4 Export of the shown (optionally filtered) retrieval | `78e26e1` | First audit REJECT (A94-01 to A94-05); remediated; second audit **ACCEPT WITH EXPLICIT LIMITATIONS**; owner authorised acceptance and one local commit | `docs/evidence/a9-4/A94_EVIDENCE.md` sections J, K | A94-05 wording (K.3); K.5 gaps; no XLSX |
| A9.5 Named retrieval-filter summary and details | `71a34ab` (escape fix `145c17e`) | Six independent REJECT verdicts and six remediations, followed by the seventh independent audit's **ACCEPT WITH EXPLICIT LIMITATIONS**. The owner formally accepted A9.5 with explicit limitations on 2026-11-25 after seven native Windows manual passes, including a successful Narrator check | [A9.5 evidence](../evidence/a9-5/A95_EVIDENCE.md#formal-owner-acceptance-2026-11-25) | A95-04, verification gaps and the single-submitter, single-FIFO-worker ordering assumption |
| A9.6 Single coded-quotation retrieval tab in centre area (C9, C10, C11) | `0b26eeb` | Independent audit and formal owner acceptance (2026-12-01): **ACCEPT WITH EXPLICIT LIMITATIONS** after 7 native Windows manual QA scenarios and C8 J1.5 walkthrough (identical SHA-256) | [A9.6 evidence](../evidence/a9-6/A96_EVIDENCE.md) | `gui_smoke_a92d.py` / `gui_geometry_a92d.py` not re-run natively; native min height 545 px; single-submitter / single-FIFO-worker ordering preserved |
| **A9-close** (Milestone **A9** closure: C1–C12) | `dbf3759` | Independent audit: **ACCEPT WITH EXPLICIT LIMITATIONS** (no blocking findings). Formal owner acceptance on 2026-12-01; **A9 formally closed** | [A9 closeout](../evidence/a9-close/A9_CLOSEOUT.md) | Carried-forward A9.3d/A9.3e/A9.4/A9.5/A9.6 limitations, D5 outside A9, and ADR-001 document-view Narrator gate (`A9_CLOSEOUT.md` section 5) |
| **M4 / A8 (Memos)** (`A8.1`, `A8.2`, `A8.3`) | `bcdab07` (`A8.1`), `5888bcc` (`A8.2`), `9fe44d9` (`A8.3`) on `m1/a8` | `A8.1` (schema v3, `2 → 3`/`1 → 2 → 3` migrations, `check_full_v3`) and `A8.2` (memo repository, transactional commands, ID-based evidence navigation, quotation comments) independently audited clean; `A8.3` (central **Memos** tab, `Ctrl+M`, verbatim editor, bidirectional link/comment dialogs) independently audited (**APROBADO LIMPIO**, 0 findings) and formally owner-accepted on 2026-12-02 after 6/6 native Windows desktop QA checks — **ACCEPT WITH EXPLICIT LIMITATIONS**; **Milestone M4 / A8 complete** | [A8.1](../evidence/a8-1/A81_EVIDENCE.md), [A8.2](../evidence/a8-2/A82_EVIDENCE.md), [A8.3](../evidence/a8-3/A83_EVIDENCE.md) | Memo Markdown export (`A12`/`M6`); `delete_document`/`delete_quotation`/`delete_code` UI commands; no destructive process-kill fault campaign for v3; live screen-reader (Narrator/NVDA), high-contrast and 200% DPI checks carried forward to `A13`/`A14`; pre-existing `+1 px` `group_hint` height shift |
| **M5 / A10 (Search & KWIC)** (`A10.1`, `A10.2`, `A10.3`) | `bf1e0a5` (`A10.1`), `0c2232c` (`A10.2`), `6c53fec` (`A10.3`) on `OcraOcra/a10-3` | `A10.1` (domain search model, literal NFD+`Mn` Unicode folding view, lazy grapheme-aligned KWIC engine), `A10.2` (chunked current-revision readers, bounded session LRU cache, single-read `app/search.py`, empirical `@pytest.mark.large` latency confirming no FTS5 needed, schema v3 preserved), and `A10.3` (central **Búsqueda** tab at index `3`, `Ctrl+Shift+F`/`Ctrl+F`, 5-column KWIC table, `Alcance…` scope filter, `Cargar más…` pagination, fail-closed jump-to-offset with one-click quotation creation) each independently audited (**`Aspicio-Auditor`: `APPROVE`** on all 3 increments) and formally owner-accepted on 2026-12-03 after `5/5 PASS` manual native Windows desktop QA — **ACCEPT WITH EXPLICIT LIMITATIONS**; **Milestone `A10` complete** | [A10.1](../evidence/a10-1/A101_EVIDENCE.md), [A10.2](../evidence/a10-2/A102_EVIDENCE.md), [A10.3](../evidence/a10-3/A103_EVIDENCE.md) | KWIC export (`A12`/`M6`); direct quotation creation from a search hit without jumping to the document (Tier C); literal NFD+`Mn` folds Spanish `ñ` to `n` under `Ignorar tildes`; live screen-reader (Narrator/NVDA), high-contrast and 200% DPI checks carried forward to `A13`/`A14` |
| **M5 / A11 (Comparative retrieval)** (`A11.1`, `A11.2`, `A11.3`) | `edf764a` (`A11.1`), `a33ccc3` (`A11.2`), `884f088` (`A11.3`) on `OcraOcra/a11-3` | `A11.1` (pure domain comparative model, `2..20` slice bounds, pure slice comparison `D3`, explicit `Sin valor` / no synthetic `"Sin grupo"` `D4`, canonical validation), `A11.2` (single-read constant-SQL `app/comparative.py`, exact overlap transparency without silent deduplication, independent read-only SQL oracle campaigns, `@pytest.mark.large` verification, schema v3 preserved), and `A11.3` (non-closable central **Comparación** tab at index `4`, `Ctrl+Shift+R`, compact `Comparar` button on `memos_bar`, `Comparar código…` context menu, pure-UI `ComparisonDialog`, `ComparisonPanel` with instant in-memory `Lado a lado` / `Uno tras otro` toggle, exact ID-based jump, decoupled modal `ContextDialog` with modal focus restoration, live reconciliation/invalidation) each independently audited (**`Aspicio-Auditor`: `APPROVE`** on all 3 increments; `A11.3`: 0 blocking findings, 0 observations) and formally owner-accepted on 2026-12-06 after `6/6 PASS` manual native Windows desktop QA — **ACCEPT WITH EXPLICIT LIMITATIONS**; **Milestone `A11` (and ROADMAP M5) complete** | [A11.1](../evidence/a11-1/A111_EVIDENCE.md), [A11.2](../evidence/a11-2/A112_EVIDENCE.md), [A11.3](../evidence/a11-3/A113_EVIDENCE.md) | Comparative export (`A12`/`M6`); candidate-quotation loading cost matches `A9.1d`; live screen-reader (Narrator/NVDA), high-contrast and 200% DPI checks carried forward to `A13`/`A14`; external Win32 `OpenClipboard(0)` `ERROR_ACCESS_DENIED` on pre-existing `test_ui_a93c2b3_expanded_context.py` in automated native `tests/ui` (passed offscreen and verified interactively in manual QA) |

### 4.2 Implemented and verified (stage-level evidence; no separate acceptance verdict found in the evidence)

| Increment(s) | Commit(s) | Summary | Evidence |
|---|---|---|---|
| Stage 6a / 6b / 6b.1 / 6b.2 | `1c9fcf4`, `4acf8f1`, `6347809`, `e833fb2` | Large-document validation and a navigation fix; retrieval by code and subcodes; shared fail-closed code hierarchy; strict latest-request-wins | `docs/evidence/stage-6a`, `stage-6b`, `stage-6b1`, `stage-6b2` |
| A7.1 to A7.5 | `c1cc7ab`, `8cedbc9`, `1b77b9d`, `c148f6c`, `d97db92`, `70814e4`, `4c5dba4` | Schema v2, consent-based migration, document groups, typed attributes, integrated closeout: "A7 core complete, with documented requirement gaps" | `docs/evidence/a7-2c` to `a7-5` |
| A7.6 | `ab8bc04` | **Documentos** navigator filter by group/attribute (closes the navigator-filter gap named in A7.5) | `docs/evidence/a7-6/A76_EVIDENCE.md` |
| A9.1a to A9.1d | `3d4604d`, `9fb2c53`, `4ed02bd`, `ead83b6` | Pure `RetrievalFilter`, filtered retrieval at domain/app level, independent SQL oracle, large-project verification. "A9.1 complete at the domain and application layers" | `docs/evidence/a9-1a` to `a9-1d` (closeout: `docs/evidence/a9-1d/A91D_CLOSEOUT.md`) |
| A9.2a to A9.2d | `4a1098a`, `e1ae8f9`, `218dcf8`, `4a99bdf`, `7d1372c` | Worker requests, filter dialog, panel integration, metadata-change sync, native Windows acceptance. "A9.2 is complete; A9 as a whole is NOT complete" | `docs/evidence/a9-2a` to `a9-2d` (closeout: `docs/evidence/a9-2d/A92D_CLOSEOUT.md`) |
| A9.2e, A9.2f | `27a6e01`, `a16c113` | Compact retrieval panel; keyboard-accessible retrieval details | `docs/evidence/a9-2e`, `a9-2f` |
| A9.3a to A9.3c3.4 | `2ae2486`, `8c97641`, `a40afc6`, `9189db9`, `b2ab6df`, `555628c`, `65b725b`, `afe0300`, `61308d4`, `f46659e`, `194f180`, `4cbe833` | Exact bounded Unicode context, revision-safe context query and worker request, preview widget and bottom stack, live preview, **Ampliar contexto** window, native acceptance, harness corrections. A9.3c3.3 has no commit or evidence file of its own (see A93D section 1) | `docs/evidence/a9-3a` to `a9-3c3-4` |

Earlier milestone work (M1 Stages 1 to 5: toolchain, Unicode baseline, storage, backups, recovery, first UI slice, exports) is on `m1/stage-*` branches and in `docs/evidence/stage-4`, `docs/handoffs/STAGE5_TO_STAGE6.md` (historical handoff, not superseded in its factual parts but older than this file) and the git log. Not indexed here.

## 5. Roadmap and open work

The high-level plan is `docs/roadmap/ROADMAP.md` (milestones M0 to M7, no dates). It does **not** track the A-series stages, and it states **no priority order** among the open items below. Anything labelled "recommendation" is mine, not an approved decision.

### 5.1 Explicitly required, unfinished (Tier A, `docs/product/MVP_SCOPE.md`)

| Item | Status from source and documents |
|---|---|
| **A9** (Retrieval with filters and quotations in context) | **Formally closed (2026-12-01)** with explicit limitations (`dbf3759`, `docs/evidence/a9-close/A9_CLOSEOUT.md`). All approved closing items **C1–C12 are `MET`** (`docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md`) |
| **A8** (Memos; ROADMAP M4) | **Complete (2026-12-02)** with explicit limitations at `9fe44d9` on `m1/a8` (`A8.1` `bcdab07`, `A8.2` `5888bcc`, `A8.3` `9fe44d9`; schema v3; [A8.3 evidence](../evidence/a8-3/A83_EVIDENCE.md)). Memo Markdown export remains under A12 / M6 |
| **A10** (Search & KWIC; ROADMAP M5) | **Complete (2026-12-03)** with explicit limitations at `6c53fec` on `OcraOcra/a10-3` (`A10.1` `bf1e0a5`, `A10.2` `0c2232c`, `A10.3` `6c53fec`, descending from `cfd4647`; schema v3 preserved, no FTS5 needed; 4 central tabs `Documento` [0], `Citas codificadas` [1], `Memos` [2], `Búsqueda` [3]; [A10.3 evidence](../evidence/a10-3/A103_EVIDENCE.md)). KWIC export remains under A12 / M6 |
| **A11** (Comparative retrieval; ROADMAP M5) | **Complete (2026-12-06)** with explicit limitations at `884f088` on `OcraOcra/a11-3` (`A11.1` `edf764a`, `A11.2` `a33ccc3`, `A11.3` `884f088`, descending from `be30c23`; schema v3 preserved, single-read constant-SQL retrieval; 5 non-closable central tabs `Documento` [0], `Citas codificadas` [1], `Memos` [2], `Búsqueda` [3], `Comparación` [4]; [A11.3 evidence](../evidence/a11-3/A113_EVIDENCE.md)). Completes ROADMAP M5 alongside closed A9 and completed A10 |
| **A12** Exports (ROADMAP M6) | **Next candidate milestone** (pending explicit owner authorization). CSV/Markdown/text exports of quotations, codebook and the shown retrieval exist. **XLSX is not implemented** (A9.4 explicitly excluded it); KWIC export, memo Markdown export and the **REFI-QDA text-subset export** do not exist. A12 is therefore not met |
| A3 DOCX text extraction with omission report | Not implemented; ROADMAP M3 |
| A1 backup restore | Backups are created and verified; there is no restore function or UI (manual procedure only, `docs/architecture/DATA_MODEL.md` section 5). A7.5 calls this a pre-existing release blocker |
| A13, A14, A15 | Spanish UI exists but full translatability and the journey acceptance (J1 to J3 through the GUI) are not shown as done. A14/A15 are not accepted |

### 5.2 Planned later milestones

M6 exports/restore UI/REFI export and MVP acceptance; M7 REFI-QDA import (Tier C, high-priority optional). Tier B/C/D lists: `docs/product/MVP_SCOPE.md`. LGPL release verification before any distribution: `docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md`.

### 5.3 Technical debt and known issues

Section 6 (limitations). Also: no `delete_document`, `delete_quotation`, or `delete_code` commands (each future delete command must delete relevant `memo_link` rows explicitly alongside `coding`/group-membership/attribute-value rows inside its `BEGIN IMMEDIATE` transaction after a pre-destructive backup, because schema v3 uses `ON DELETE RESTRICT` on `memo_link` targets: `docs/architecture/DATA_MODEL.md` §2.6 and §4, `docs/architecture/ARCHITECTURE.md` section 3); no CI or packaging; the ADR-001 Narrator gate for the document view is pending since M0 (`ADR-001` carried-forward items; `docs/roadmap/M0_SPIKES.md` S3).

### 5.4 Optional enhancements (recorded, unscheduled)

Visible "Ampliar" label (needs authorisation to revise the A9.3c2a width-allowance test); retrieval optimisation reading only quotations of documents in scope (`docs/evidence/a9-1d/A91D_CLOSEOUT.md`); automatic options refresh after `REFERENCE_NOT_FOUND` from a filtered retrieval (`docs/evidence/a9-2d/A92D_CLOSEOUT.md` section 8); summary on its own line or wider default column.

### 5.5 Undefined or ambiguous requirements

- **A9 closing checklist (resolved, 2026-12-01):** `docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md` defined C1 to C12; all 12 items are now `MET` (`docs/evidence/a9-close/A9_CLOSEOUT.md`).
- **D5 shortcuts (`Ctrl+K`, `Ctrl+Q`, `Ctrl+M` in `docs/product/UX_WORKFLOWS.md` section 2; decided 2026-12-01):** Kept as contractual and marked outside A9 (`docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md` section 5). **`Ctrl+M` is now implemented in `A8.3` (`9fe44d9`)**; `Ctrl+K` and `Ctrl+Q` remain tracked as an open A5/A6 gap.
- **Minimum supported display:** Native minimum window height improved from 572 px to **545 px** in A9.6 (`docs/evidence/a9-6/A96_EVIDENCE.md` section 4), still 1 px above a 544 px usable height at 1024 x 576; 1280 x 720 at 100 % remains provisional and real small-display/DPI verification is carried forward to A14.
- **Historical-revision navigation:** Enter and double-click on a historical-revision row now have an automated test proving visible refusal without re-anchoring (C6, `dbf3759`). A future exact navigation path from a historical revision to its snapshot remains unbuilt.

### 5.6 Next development decision

Milestone **`A11` (Comparative retrieval)** is complete (`884f088` on `OcraOcra/a11-3`, **ACCEPT WITH EXPLICIT LIMITATIONS**, [A11.3 evidence](../evidence/a11-3/A113_EVIDENCE.md)), completing **ROADMAP M5** alongside completed **`A10` (Search & KWIC)** (`6c53fec` / `be30c23`, [A10.3 evidence](../evidence/a10-3/A103_EVIDENCE.md)), completed **M4 / `A8` (Memos)** (`9fe44d9`, [A8.3 evidence](../evidence/a8-3/A83_EVIDENCE.md)), and formally closed **`A9`** (`dbf3759`, [A9 closeout](../evidence/a9-close/A9_CLOSEOUT.md)).

- **Next milestone:** **`A12` / `M6` — Exports & Interoperability** (XLSX, KWIC export, memo Markdown export, **REFI-QDA text-subset export**, plus M6 backup restore UI and MVP acceptance — or **A3 DOCX extraction** from M3 if the owner sequences it first; **M7 REFI-QDA import** remains Tier C high-priority optional). Explicit owner authorization of next-milestone selection, scope, and acceptance criteria is required before implementation begins.
- **Remaining unfinished MVP items:** **A12 / M6** (XLSX / KWIC / memo Markdown / REFI-QDA text-subset exports, backup restore UI, delete-document/quotation/code commands, open D5 shortcuts `Ctrl+K`/`Ctrl+Q`, and end-to-end MVP journey acceptance A13–A15) and **A3 DOCX extraction** (M3).
- **Separate documentation follow-up:** With owner authorization, synchronize status notes in `docs/product/MVP_SCOPE.md`, `docs/product/UX_WORKFLOWS.md`, `docs/architecture/ARCHITECTURE.md`, and `docs/roadmap/ROADMAP.md` to reflect closed A9, completed M4 / A8, and completed M5 (`A10` + `A11`) (`docs/architecture/DATA_MODEL.md` was reconciled at schema v3 in `cfd4647`, and this handoff is reconciled in the A11 closeout).

## 6. Known limitations and unresolved issues

Classes: **CB** confirmed bug, **AL** accepted limitation, **IU** intermittent, unknown cause, **VG** verification gap, **CF** closed finding (do not reopen without new evidence).

| Class | Item | Evidence |
|---|---|---|
| VG | **M5 / A11 verification gaps:** Live manual screen-reader checks (Narrator/NVDA), high-contrast themes, and 200% DPI scaling for the Comparative retrieval surface remain carried forward to cross-cutting `A13`/`A14` verification (`6/6 PASS` functional manual desktop QA passed on native Windows, including interactive clipboard copy in modal `ContextDialog`, alongside automated offscreen/native keyboard and `479 x 545` geometry checks across all 5 central tabs). | [A11.3 evidence](../evidence/a11-3/A113_EVIDENCE.md) §§3.1–3.2, 5–6 |
| AL | **M5 / A11 out-of-scope and query-cost items:** Comparative export belongs to `A12`/`M6`; identical to `app/retrieval.py` (`A9.1d`), `retrieve_comparative_in` loads candidate quotations for the selected code(s) before keeping the union across slices (constant SQL across `K = 2..20`, empirical median ~238–266 ms across 20 overlapping groups on the 300-document dispersed world); pure slice comparison intentionally excludes nested `RetrievalFilter` (`D3`) and synthetic `"Sin grupo"` (`D4`). | [A11.1](../evidence/a11-1/A111_EVIDENCE.md) §2, [A11.2](../evidence/a11-2/A112_EVIDENCE.md) §§3.2, 6, [A11.3](../evidence/a11-3/A113_EVIDENCE.md) §5 |
| VG | **M5 / A10 verification gaps:** Live manual screen-reader checks (Narrator/NVDA), high-contrast themes, and 200% DPI scaling for the Search & KWIC surface remain carried forward to cross-cutting `A13`/`A14` verification (`5/5 PASS` functional manual desktop QA passed on native Windows, alongside automated offscreen/native keyboard and `479 x 545` geometry checks). | [A10.3 evidence](../evidence/a10-3/A103_EVIDENCE.md) §§5, 7 |
| AL | **M5 / A10 out-of-scope and folding items:** KWIC export belongs to `A12`/`M6`; direct quotation creation from a search hit without jumping to the document is deferred to Tier C; literal NFD+`Mn` diacritic folding folds Spanish `ñ` to `n` under `Ignorar tildes` (unchecking preserves strict `ñ` vs `n` and NFC vs NFD distinction); revisions exceeding `MAX_SEARCH_CACHE_CP = 16_000_000` are searched accurately without caching. | [A10.1](../evidence/a10-1/A101_EVIDENCE.md) §5, [A10.2](../evidence/a10-2/A102_EVIDENCE.md) §6, [A10.3](../evidence/a10-3/A103_EVIDENCE.md) §5 |
| VG | **M4 / A8 verification gaps:** `tools/fault_harness.py` / `tools/fault_worker.py` were updated and static/unit-tested for schema v3, but no destructive `--destructive` process-kill fault campaign was run for `1 → 2 → 3` / `2 → 3`; live screen-reader (Narrator/NVDA), high-contrast and 200% DPI checks for the Memos surface remain carried forward to cross-cutting `A13`/`A14` verification (6/6 functional desktop QA checks passed on native Windows). | [A8.1 evidence](../evidence/a8-1/A81_EVIDENCE.md) §5, [A8.3 evidence](../evidence/a8-3/A83_EVIDENCE.md) §§5–6 |
| AL | **M4 / A8 out-of-scope items:** memo Markdown export belongs to `A12`/`M6`; UI commands for `delete_document`, `delete_quotation`, and `delete_code` remain unbuilt; populating `group_hint` on an empty-groups project retains the pre-existing `+1 px` minimum-height shift (`479 x 545` → `479 x 546`). | [A8.3 evidence](../evidence/a8-3/A83_EVIDENCE.md) §5 |
| AL (UI tooltip) | **A95-04.** A visible Qt tooltip belonging to another widget can be transiently affected if its text is byte-identical to the previous summary tooltip. Prior independent audits classified this as nonblocking. | [A9.5 acceptance limitations](../evidence/a9-5/A95_EVIDENCE.md#accepted-limitations-and-verification-gaps) |
| VG | A9.5's owner checked native resizing and legibility and confirmed Narrator reading in the retrieval details; A9.6's owner completed 7 native Windows QA scenarios and the C8 J1.5 walkthrough with verified SHA-256 (`docs/evidence/a9-6/A96_EVIDENCE.md`). NVDA, broader assistive technology, real-monitor mixed-DPI, multi-monitor placement and independent large-project performance remain unverified. | [A9.5 acceptance limitations](../evidence/a9-5/A95_EVIDENCE.md#accepted-limitations-and-verification-gaps), [A9 closeout](../evidence/a9-close/A9_CLOSEOUT.md) |
| AL | A9.5 retrieval-display provenance assumes a single GUI submitter and one FIFO worker; A9.6 preserves this by enforcing a single centre retrieval tab (`center_tabs`). Revisit the ordering proof if future changes introduce concurrent execution. | [A9.5 acceptance limitations](../evidence/a9-5/A95_EVIDENCE.md#accepted-limitations-and-verification-gaps), [A9.6 evidence](../evidence/a9-6/A96_EVIDENCE.md) |
| VG | `tools/gui_smoke_a92d.py` and `tools/gui_geometry_a92d.py` were not re-run natively after the A9.6 tab restructure. | [A9 closeout](../evidence/a9-close/A9_CLOSEOUT.md) |
| AL (UI wording) | **A94-05 residual:** after a stale-result refusal the message "se están buscando de nuevo" may stay on screen after the refresh succeeded. Export eligibility is decided by the predicate, not the message. Deliberately not fixed | `docs/evidence/a9-4/A94_EVIDENCE.md` K.3 |
| VG | A9.4: no native Windows run, no real `QFileDialog`, no physical keyboard or screen reader pass; no large-project timing or memory measurement of the export and its full-result comparison; no project-wide gate run on the final tree | `docs/evidence/a9-4/A94_EVIDENCE.md` K.5 |
| VG | A9.3e: native Win32 clipboard state after a **refused** copy not read; `mime.clear()` fallback (`mime_not_exact`) has no native transfer check; human key presses and a larger native loop not run. Native fidelity of successful copies (12/12 trials) is verified for the synthetic corpus | `docs/evidence/a9-3e/A93E_EVIDENCE.md` header, E.2, G |
| IU | **Intermittent Qt process abort** (`0xC0000409`, no traceback) in `tests/ui/test_ui_a92f_retrieval_details.py`; recorded at A9.3c2b1, A9.3c2b3 and A9.3e (A9.3c3.1 reports one in `tests/ui/test_ui_a93c1_context_worker.py`); in A9.3e it also reproduced on a pristine export of the previous HEAD (so not caused by A9.3e); not seen in A9.4 runs; **not explained, not claimed fixed**. Non-blocking unless an application crash or reproducible acceptance-critical failure is shown. If it recurs keep exit code, Windows Event Log entry and a `-X faulthandler` log | `A93D` decision E and section 7; `docs/evidence/a9-3c3/A93C3_EVIDENCE.md` section 12; `docs/evidence/a9-3e/A93E_EVIDENCE.md` section D |
| IU | **Storage handle anomaly:** `tests/storage/test_project_lock.py::test_repeated_sessions_leak_no_handles` (`219 <= 217`) failed once in an A9.3e full-gate run, passed in isolation; a different storage test (`test_locking.py ... one_owner[3]`) failed once in a storage-only run; during C12 Run 2 (`tools/check.py`), `test_refused_openings_leak_no_handles` (`220 <= 218`) failed once and passed in Runs 1 & 3 and 32/32 in isolation. Root cause not established. Not treated as a product defect | `docs/evidence/a9-3e/A93E_EVIDENCE.md` section D; `docs/evidence/a9-close/A9_CLOSEOUT.md` section 4.3 |
| IU | External Win32 `OpenClipboard` contention/denial caused 1 failure in `test_ui_a93c2b3_expanded_context.py` during C12 native `tests/ui` Runs 2–3 (`0x800401d0`, passed cleanly in Run 4: 967/967 once freed) and again during `A11.3` whole-directory native `tests/ui` (`OpenClipboard(0)` `ERROR_ACCESS_DENIED` / `GetLastError() == 5`, while passing offscreen in `tools/check.py` and verified interactively in `A11.3` manual desktop QA) | `docs/evidence/a9-close/A9_CLOSEOUT.md` section 4.4; [A11.3 evidence](../evidence/a11-3/A113_EVIDENCE.md) §§3.4, 6 |
| IU | Sporadic native test `test_the_resize_after_open_sequence_behaves_the_same_with_and_without_an_active_filter` (about 1 in 3 in one report, 6/6 passes later) and one unexplained failed native smoke run; treat the native smoke as strong but not perfectly deterministic | `docs/evidence/a9-3c3-4/A93C34_EVIDENCE.md` section 11; `A93D` section 7 |
| AL | A9.3 product limitations: icon-only **Ampliar contexto** (poor discoverability); overview shows about one line of text at 1024 x 576; native minimum window height improved from 572 px to 545 px in A9.6 (`docs/evidence/a9-6/A96_EVIDENCE.md`) | `A93D` decisions A to C; `docs/product/UX_WORKFLOWS.md` section 2; `docs/evidence/a9-close/A9_CLOSEOUT.md` section 5 |
| IU/AL | Realised window geometry 1278 x 714 for a 1280 x 720 request at 125 %: unexplained, non-blocking | `A93D` decision D; `A93C34` section 8 |
| VG | **Carried-forward `NOT VERIFIED` items (A9.3d / A9.5 / A9.6):** screen readers (NVDA; Narrator passed for A9.5 details), high-contrast, 200 % scaling, real 1024 x 576 display, mixed-DPI by a human, physical keypad Enter, physical Menu key, immediate Escape after the window opens, understandability of icon-only control. (C6 historical-row test, C8 SHA-256 walkthrough, and whole-directory native `tests/ui` are now **closed** in `A9-close`) | `A93D` section 6; `docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md` section 2; `docs/evidence/a9-close/A9_CLOSEOUT.md` section 5 |
| VG | ADR-001's Narrator readability gate for the document view and the carried-forward accessibility items remain pending. The owner's A9.5 Narrator check covered the retrieval details. | ADR-001, `docs/product/UX_WORKFLOWS.md` section 6, [A9.5 owner checks](../evidence/a9-5/A95_EVIDENCE.md#owner-executed-native-windows-checks) |
| AL (UX) | A filtered retrieval that meets `REFERENCE_NOT_FOUND` fails closed and does not refresh the filter options (the navigator filter does); filter summary and counts line are cut or wrap at default widths | `docs/evidence/a9-2d/A92D_CLOSEOUT.md` sections 8, 12 |
| AL | A9 retrieval loads every candidate quotation of the code before filtering (cost follows the unfiltered result); not optimised | `docs/architecture/ARCHITECTURE.md` section 3 (A9.1), `docs/evidence/a9-1d/A91D_CLOSEOUT.md` |
| AL | Grapheme segmentation follows the pinned `regex` library (Unicode 18 data with GB9c in its Unicode 17 form); conformance to Unicode 18 UAX #29 is not claimed | `docs/architecture/UNICODE_CONTRACT.md` section 5, `docs/evidence/a9-3a/A93A_EVIDENCE.md` |
| VG | G1 shrink-then-grow window finding and a +1 px minimum-height shift on group rename: pre-existing, untouched | `docs/evidence/a7-5/A75_CLOSEOUT.md`; `docs/evidence/a9-2d/A92D_CLOSEOUT.md` section 12 item 4 |
| CF | A94-01 to A94-04 (superseded export, incomplete staleness comparison, export enabled during refresh, CSV filter traceability): resolved and confirmed by the second audit | `docs/evidence/a9-4/A94_EVIDENCE.md` K.1 |
| CF | Stage 6a navigation defect (late targets outside the viewport) fixed in `1c9fcf4`; Stage 6b stale-display defect fixed in 6b.2; A9.3c3.2 modal-focus and header-width defects fixed; A9.3e eager `PositionMap` regression fixed before commit; invalid native test assumptions corrected in A9.3c3.4 (no acceptance condition weakened) | respective evidence files |

Under the recorded acceptance decisions, the evidence reports **no confirmed acceptance-blocking correctness defect** open in A9.3 or A9.4. That is not a claim that everything is fixed: A94-05 (a confirmed, nonblocking user-interface wording issue) is an accepted, unresolved limitation, and the intermittent, unexplained and unverified items above remain open. This list is a selection, not a log of every minor finding.

## 7. Development workflow

The workflow is human-controlled, incremental and provider-independent. Any capable agent may implement or audit; none is technically required. The auditor should be a different session or model than the implementer (historically an independent OpenAI Codex session played that role; nothing in the repository depends on it).

1. Inspect the real Git state and the applicable requirements and ADRs.
2. Select **one explicitly authorised** increment and state its acceptance criteria and failure cases.
3. Implement within the bounded scope. For bugs, write the failing test first where practical; include Unicode fixtures for anything touching text or offsets.
4. Run focused and relevant regression tests, formatter, linter, type checks and import contracts (section 8). Report exactly what ran, what failed and what did not run.
5. Preserve evidence (a `docs/evidence/<stage>/` record with baseline, commands, results, limitations) and do not overstate it.
6. Leave the implementation **uncommitted**.
7. Request an independent audit.
8. Correct confirmed findings; record rejected or partially resolved findings honestly (see A9.4 sections J and K).
9. Obtain an independent re-audit when the first verdict was REJECT or the changes were substantial.
10. Obtain the human's acceptance decision (with explicit limitations when applicable).
11. Make a local commit only when the human authorises it.
12. After acceptance, update this handoff, the status notes in `docs/product/MVP_SCOPE.md`/`docs/product/UX_WORKFLOWS.md`/`docs/architecture/ARCHITECTURE.md` (with authorisation) and the roadmap status.

**Authorisation required** (`CLAUDE.md` "Ask the user before", plus the working practice above): commits, pushes, merges, branch changes, any dependency (state licence and any network I/O), ADR or MVP-scope change, destructive or irreversible schema migration, any network feature, initialising or restructuring the repository, publishing anything, and any scope expansion. Never open or modify real research data; use synthetic data only.

## 8. Verification and test strategy

| Need | Where |
|---|---|
| Quality gate (the one command) | `.venv\Scripts\python.exe -I tools\check.py` runs: source scan, research-baseline manifest, `ruff format --check`, `ruff check`, `mypy` (strict), import-linter, `pytest -m "not large"`, `pytest -m large`. It refuses to run outside the repository's Python 3.15 venv or without `-I`. Read `tools/check.py` rather than this table for exact steps |
| Test layout | `tests/unit`, `tests/storage` (includes fault, recovery, migration), `tests/app` (includes SQL-oracle and golden tests), `tests/ui` (Qt), `tests/meta` (layering, source scan, typing policy), `tests/regression` (baseline fixtures, grapheme oracle); `large` marker = the ~1.9 M code point synthetic project (`tools/large_corpus.py`, `tools/large_project.py`) |
| Running a subset | `.venv\Scripts\python.exe -I -m pytest <path>`; pytest options are in `pyproject.toml` (`--strict-markers`, `xfail_strict`, `testpaths`) |
| UI test conventions | `tests/ui/conftest.py`: headless `offscreen` Qt by default; native Windows only by starting a **fresh** pytest process with `ASPICIOQDA_UI_TEST_PLATFORM=windows`. Synthetic projects under `tmp_path`; windows closed after each test; replies can be held to test freshness (the `Held` pattern) |
| Native acceptance tools (not in the gate; need a visible desktop) | `tools/gui_smoke_a92d.py`, `tools/gui_geometry_a92d.py`, `tools/gui_smoke_*.py`, `tools/gui_geometry_probe.py`; native clipboard probe `tests/ui/a93e_native_clipboard_probe.py` (replaces the user's clipboard; needs `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` and explicit authorisation) |
| Benchmarks and oracles | `tools/*benchmark*.py`, `tools/retrieval_smoke.py`; independent read-only `sqlite3` oracles live inside the tests, not in production code |
| Fixtures | Synthetic only. Research-derived fixtures: `docs/research-baseline/` (`docs/research-baseline/MANIFEST.sha256`, `docs/research-baseline/PROVENANCE.md`; hashes checked by the gate) |
| Evidence records | `docs/evidence/<stage>/`; the acceptance criteria and regression expectations are in `docs/product/MVP_SCOPE.md` section 4 and in each evidence file's criteria table |
| Start the application | `.venv\Scripts\python.exe -m aspicioqda.ui` |
| Environment | `.venv` (Python 3.15.2) is not committed. Offline install from a local wheelhouse with hash pins: see the header of `requirements/dev.txt`. Do not add dependencies without authorisation |

**Executed versus reported.** Every test count in this file and in the evidence is a number someone reported at a given commit. Treat it as a claim, not a fact about the current tree. Evidence files distinguish "run by the implementer", "run by the auditor" and "not run"; A9.4 K.4 says the auditor's own pytest execution is not claimed. To know the present state, run the relevant commands and read the output.

**History to know.** Both the unrestricted full quality gate (`tools/check.py`, 8/8 PASS) and whole-directory native Windows `tests/ui` passed cleanly at `A9-close` (`dbf3759`: 3229 passed, 5 skipped, 85 `large` passed; native `tests/ui` 967 passed, 12 skipped; `docs/evidence/a9-close/A9_CLOSEOUT.md` sections 4.3–4.4), at **M4 / A8 completion** (`9fe44d9` on `m1/a8`: **3370 passed, 5 skipped, 85 `large` passed**; native `tests/ui` **982 passed, 12 skipped**; `docs/evidence/a8-3/A83_EVIDENCE.md` sections 3.2–3.3), and at **M5 / A10 completion** (`6c53fec` on `OcraOcra/a10-3`: **3542 non-large selected PASS, 88 `large` passed**; native `tests/ui` **992 passed, 12 skipped**; `docs/evidence/a10-3/A103_EVIDENCE.md` sections 3.3–3.4); at **M5 / A11 completion** (`884f088` on `OcraOcra/a11-3`), `tools/check.py` passed **8/8 PASS** (**3729 passed, 5 skipped, 95 `large` passed**), focused native `test_ui_a113_comparison.py` passed **10/10**, and whole-directory native `tests/ui` ran **1001 passed, 12 intentional skips, 1 external failure** (host Win32 `OpenClipboard(0)` `ERROR_ACCESS_DENIED` on pre-existing `test_ui_a93c2b3_expanded_context.py`, passing offscreen and verified interactively in `6/6 PASS` manual desktop QA; `docs/evidence/a11-3/A113_EVIDENCE.md` sections 3.2–3.4 and 6). Do not rerun thousands of tests for a documentation-only or trivial UI change: run the focused files and the static checks, and run the full gate when an increment changes behaviour broadly or when an acceptance record needs one. If the full gate fails, keep the raw log, bound the investigation and report; do not hide a failure by rerunning until green.

## 9. Documentation discrepancies register

D1 to D3 were confirmed stale and **corrected in the original handoff commit** (`3c5f312`), with minimal status edits and no change to requirements, scope, ADR-001 or evidence files. Their original description records the reason for the edit. See `git log -- docs/architecture/ARCHITECTURE.md docs/product/UX_WORKFLOWS.md`. D4 is **unresolved** and needs a human decision; D5 was decided on 2026-12-01 and is partially resolved (`Ctrl+M` implemented in `9fe44d9`; `Ctrl+K`/`Ctrl+Q` remain open). D6 and D7 are historical evidence and are not to be edited.

| # | Where | Discrepancy | Authority to follow |
|---|---|---|---|
| D1 **(corrected)** | `docs/architecture/ARCHITECTURE.md` section 3: the A9.1 bullet ("the quotation context preview, centre-area tabs and the rest of A9 are **not** implemented") and the A9.2 "Not implemented" bullet (lists "The quotation **context preview**") | **Stale.** The context preview, **Ampliar contexto** and navigation are implemented and accepted with limitations. `docs/architecture/ARCHITECTURE.md` does not describe the A9.3 modules (`src/aspicioqda/app/context.py`, `src/aspicioqda/text/context.py`, `src/aspicioqda/ui/context_preview.py`, `src/aspicioqda/ui/context_dialog.py`) at all | `docs/product/MVP_SCOPE.md` A9 status note, `docs/evidence/a9-3d/A93D_ACCEPTANCE.md`, source. The A9.4 closure (K.7) updated only the export sentences — **Correction:** the A9.1 bullet no longer says the preview is unimplemented; the "Not implemented" bullet lists only the centre-area tabs, comparative retrieval and the summary names; a new Quotation context (A9.3) bullet describes the accepted functionality. A9 is still not marked complete. |
| D2 **(corrected)** | `docs/product/UX_WORKFLOWS.md` section 2, the A9.4 paragraph header: "implemented, awaiting independent audit" | **Stale.** A9.4 was accepted with explicit limitations after the second audit | `docs/evidence/a9-4/A94_EVIDENCE.md` section K — **Correction:** the paragraph now says implemented and accepted with explicit limitations and cites `docs/evidence/a9-4/A94_EVIDENCE.md` section K. |
| D3 **(corrected)** | `docs/architecture/ARCHITECTURE.md` line 3: "Language and toolkit are **open** (ADR-001). Everything here is stack-neutral." | **Stale.** ADR-001 was accepted on 2026-11-03, and the document itself already relies on the accepted stack (Qt-free layer contracts, the native Windows Qt platform, the session worker) | ADR-001 — **Correction:** the status line now records that ADR-001 decided language and toolkit (accepted 2026-11-03; runtime amendment 2026-11-04). |
| D4 **(unresolved)** | `docs/roadmap/ROADMAP.md` | Does not mention the A-series stages used everywhere else; it still says M1 needs separate authorisation and that the production repository is not initialised, while M1 and later work are done; A7/A9 content sits under roadmap M3/M5 while branches are named `m1/*` | Evidence files and git history for status; ROADMAP for intended milestone content. A human should decide how stage status is tracked |
| D5 **(partially resolved: `Ctrl+M` implemented in `9fe44d9`; `Ctrl+K`/`Ctrl+Q` open)** | `docs/product/UX_WORKFLOWS.md` section 2: `Ctrl+K`, `Ctrl+Q`, `Ctrl+M` | Described as core interactions; owner decided on 2026-12-01 (`docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md` section 5) to keep all three contractual and mark them outside A9. **`Ctrl+M` is now implemented in `A8.3` (`9fe44d9`)**; `Ctrl+K` and `Ctrl+Q` remain an open A5/A6 gap | `docs/evidence/a9-close/A9_CLOSING_CHECKLIST.md` section 5, [A8.3 evidence](../evidence/a8-3/A83_EVIDENCE.md) §2.2 |
| D6 | `docs/evidence/a7-5/A75_CLOSEOUT.md` | Says the navigator filter is not implemented | Superseded by A7.6 (`ab8bc04`); the evidence is history, do not edit |
| D7 | `docs/evidence/a9-4/A94_EVIDENCE.md` sections A to I | Say "awaiting audit" and that `docs/product/MVP_SCOPE.md`/`docs/architecture/ARCHITECTURE.md` still list the export as open | Corrected by section K and J.7 in the same file; read the file bottom-up |

Possible further contradictions were checked only by targeted reading (statuses of the evidence index, source tree versus scope). A full cross-document audit has not been done.

## 10. Safe resumption procedure

1. Read `CLAUDE.md` and `AGENTS.md`.
2. Read this handoff.
3. Verify branch, HEAD and status (`git branch --show-current`, `git rev-parse HEAD`, `git status --porcelain=v1`, `git log --oneline -10`). Compare with section 3 and report differences before anything else.
4. Read `docs/roadmap/ROADMAP.md`, `docs/product/MVP_SCOPE.md` and the contracts relevant to the task (`docs/architecture/UNICODE_CONTRACT.md`, `docs/architecture/DATA_MODEL.md`, `docs/architecture/PRIVACY_SECURITY.md`, `docs/architecture/ARCHITECTURE.md`; the unresolved items D4 and D5 in section 9 affect the roadmap and the shortcut list).
5. Read the [A11.3 evidence record](../evidence/a11-3/A113_EVIDENCE.md) (plus [A11.1](../evidence/a11-1/A111_EVIDENCE.md) / [A11.2](../evidence/a11-2/A112_EVIDENCE.md)), the [A10.3 evidence record](../evidence/a10-3/A103_EVIDENCE.md), the [A8.3 evidence record](../evidence/a8-3/A83_EVIDENCE.md), and the [A9 closeout record](../evidence/a9-close/A9_CLOSEOUT.md) as needed for the area you will touch.
6. Identify the next **authorised** task. If none is stated, ask. Section 5.6 records that ROADMAP M5 (`A9`, `A10`, `A11`) is complete and the next candidate milestone is **`A12` / `M6` — Exports & Interoperability** (XLSX, KWIC export, memo Markdown export, REFI-QDA text-subset export, backup restore UI, MVP acceptance — or **A3 DOCX extraction** if prioritized first), pending explicit owner authorization.
7. Confirm the scope and acceptance criteria with the human before editing.
8. Touch only files the task needs; do not change unrelated files, ADRs, scope, schemas or dependencies.
9. Never modify, open or migrate real user project data; use synthetic projects under a scratch folder. Back up and consent rules for migrations apply (`docs/architecture/ARCHITECTURE.md` section 3).
10. Report any discrepancy, failing check or unverifiable claim before continuing.

Example initial prompt (provider-neutral):

> You are resuming AspicioQDA from the repository only. Read `CLAUDE.md`, `AGENTS.md`, and `docs/development/PROJECT_HANDOFF.md`. Verify the Git branch, HEAD and working tree and tell me if they differ from the handoff snapshot. Then summarise, in under 15 lines, the completed M5 (`A9`/`A10`/`A11`) baseline and the next-milestone scope (`A12` / `M6` — Exports & Interoperability: XLSX, KWIC export, memo Markdown export, REFI-QDA text-subset export, backup restore UI, plus remaining M3 `A3` DOCX extraction) as the documents state them. Do not edit, commit or run long test suites yet. Wait for me to name the next increment, its scope and acceptance criteria.

## 11. Handoff maintenance policy

Update this file (as its own authorised documentation change) when:

- an increment is **formally accepted** (update sections 3, 4, 5, 6, and the resumption pointers);
- a **material roadmap or scope decision** is made (for example the A9 closing checklist, the next increment's priority);
- a **major architectural change** lands (module boundaries, threading, persistence, schema version, runtime or dependency change);
- a **material limitation is discovered or resolved**, including a change in the intermittent-failure picture;
- a discrepancy in section 9 is corrected (mark it corrected, with the commit).

Do not update the accepted baseline because uncommitted work exists, because an increment is awaiting audit, or because a test passed. Do not delete historical acceptance outcomes: add a new row or a dated note instead. Keep it compact: link to evidence rather than copying logs or test counts, and re-verify every path and commit hash you add.
