# Handoff: M1 Stage 5 → Stage 6

Written at the Stage 5 closeout for a fresh Claude Code session. Sections marked **[verified]** were checked against the
repository at the closeout commit (the commit that adds this file, on top of `c7d9a10`). Sections marked
**[recommendation]** or **[decision needed]** are proposals, not accepted scope. The sources of truth remain those listed
in `CLAUDE.md`; this file only points to them and does not override them.

## 1. Branch and baseline [verified]
- Branch `m1/stage-5`; the last implementation commit is `c7d9a10` (Stage 5.9). This handoff is one documentation-only
  commit on top of it. Nothing of Stages 3–5 is pushed or merged (`main` and `origin` hold only older work).
- Stage 5 commits: `bb1f68f` 5.1 application services · `7a898fa` 5.2 import limits, acting author, Qt readiness ·
  `cbddd84` 5.3 first PySide6 slice · `2a1154b` 5.4 request lifecycle and UI consistency · `4c96018` 5.5 coded-quotation
  export · `9de6409` 5.7 navigation and coding removal · `fa5456c` 5.8 codebook management and hierarchy · `c7d9a10` 5.9
  codebook export. (5.6 was an analysis step without a commit.)

## 2. Runtime and environment [verified]
- Windows; Python **3.15** only (`requires-python = ">=3.15,<3.16"`); validated runtime Python 3.15.2 with SQLite 3.53.4;
  PySide6-Essentials and shiboken6 6.12.0 (hash-pinned in `requirements/runtime.txt`); `regex` for grapheme segmentation.
  Dev tools are hash-pinned in `requirements/dev.txt`. The repository's own venv is `.venv`.
- Crash recovery only runs on validated SQLite runtimes (`_VALIDATED_RECOVERY_RUNTIMES` in
  `storage/connection.py`); any other runtime fails closed. A new Python/SQLite needs re-validation (ADR-001/ADR-004).
- Start the app: `.venv\Scripts\python.exe -m aspicioqda.ui`.
- No network, telemetry or logging framework exists; there is no CI configuration in the repository.

## 3. Architecture and module boundaries [verified]
`ui → interchange → app → (text | storage) → domain`, enforced by import-linter (8 contracts in `pyproject.toml`):
layers; domain/text/storage/app/interchange are Qt-free; only `text` uses `regex`; only `storage` uses `sqlite3`;
app/interchange/ui use only the public storage API and never storage file-system internals; no network modules; no
LLM/AI frameworks. Details: `docs/architecture/ARCHITECTURE.md`.
- `domain`: records, ids, typed content-free errors, code-point offsets (`CpRange`).
- `text`: ADR-003 canonicalization, grapheme boundaries, import limits.
- `storage`: the single writer connection (`ProjectStore`), schema v1, migrations, integrity checker, lock file,
  verified online backups, crash recovery, export-file publication, and `repo` (the only module that reads/writes rows).
- `app`: `ProjectSession` (owns lock + store, one thread), commands (one transaction each), queries, export snapshots.
- `interchange`: coded-quotation and codebook renderers (`coded_quotations.py`, `codebook.py`).
- `ui`: `SessionWorker` (QThread that owns the session), `MainWindow`, `CodeTree`, `text_bridge` (UTF-16 ↔ code points),
  Spanish `messages`.

## 4. Accepted invariants [verified]
All seven ADRs are **Accepted** (ADR-004 with dated amendments A5a/A5b and decisions D8-1, D8-3). In short:
- **ADR-001** stack: Python + PySide6/Qt Widgets, LGPL obligations before any distribution; Python 3.15 runtime.
- **ADR-002** anchors: every quotation is `[start, end)` in code points, bound to a revision id + text SHA-256; no bare
  integer pair crosses a module boundary; conversions that cannot be represented fail explicitly (never snap).
- **ADR-003** canonical text: the only canonicalization is BOM removal and CRLF/CR → LF; no Unicode normalization.
- **ADR-004** persistence: one SQLite file per project, rollback journal (`DELETE`), `NORMAL` locking, `EXTRA`
  synchronous, one writer, one `BEGIN IMMEDIATE` transaction per command; backups only via the online backup API, verified,
  published by rename; a hot journal or recovery marker refuses opening; recovery is explicit and preserves evidence.
- **ADR-005** text is read-only in the MVP: **one immutable revision per document**; no revision is ever changed.
- **ADR-006** identity: UUIDs for every entity, codings included; imported GUIDs kept.
- **ADR-007** original bytes stored and retrievable byte for byte (no "export original" UI yet).
- Data model (`docs/architecture/DATA_MODEL.md`): STRICT tables, U+0000 rejected, colours `#rrggbb` lowercase, sibling
  code names unique by exact code points, no self-parent, acyclic hierarchy (commands + integrity checker), only codable
  codes applied, cascade audit §4 (no side-effect deletion of quotations, source bytes or memos).
- Unicode contract (`docs/architecture/UNICODE_CONTRACT.md`): split-cluster ranges are stored exactly and flagged;
  zero-length selections refused; the display must equal the canonical text or quotation features are disabled.

## 5. Mutation safety [verified]
- Every mutation is an `app.commands` function: one transaction on the single writer.
- **Backups before destructive changes**: import (D8-3, mandatory), removing a coding, editing or moving a code (accepted
  as destructive at Stage 5.8/5.9). A verified backup of exactly the current state is reused, otherwise created; if
  neither works, nothing changes. Opening takes a protective backup but still opens with a warning if it fails. Backup
  retention and deletion are **not** approved: backup files accumulate.
- The only mutating SQL in production code is in `storage/repo.py`: `INSERT`s, one `DELETE FROM document` (the undo inside
  `insert_document`), `delete_coding` (one coding by id **and** quotation **and** code) and `update_code` (one `UPDATE
  code SET parent_id, name, color, description, modified_at, modified_by`, guarded by the expected `modified_at`).
- Guard test `tests/storage/test_repo.py::test_revisions_cannot_be_changed_through_the_repository` pins this exactly:
  the only `update_/delete_/remove_/set_/replace_/edit_` functions are `delete_coding` and `update_code`; no `REPLACE` or
  `INSERT OR`; exactly one `UPDATE`, on `code`, with that column list (never id, `is_codable` or creation metadata);
  `DELETE FROM` only `document` and `coding`, the latter with the exact three-key `WHERE`. Do not widen it without a
  decision; add a new narrow allowance per new operation.
- Stale UI requests are refused by checking the caller's view (coding ids for removal; the full code view including
  `modified_at` for edits/moves).

## 6. Implemented functionality [verified: code + automated tests; GUI checked by native smoke runs]
- Project: create, open, close; advisory lock file; integrity check on open; future schema refused; protective backup
  on open; hot-journal/recovery-marker refusal. Crash recovery exists in `storage` (Stage 4) but has **no UI**.
- Import: one UTF-8 `.txt`/`.md` file at a time, original bytes kept, BOM/EOL changes reported, limits 8 MiB / 4,000,000
  code points.
- Viewer: read-only, exact code-point ↔ UTF-16 mapping, overlapping highlights, selected quotation emphasized and scrolled.
- Quotations from a selection (split clusters stored and flagged); codes: create (root or subcode), rename, description,
  colour, move to another parent or the root (cycles refused); a code tree with expansion and selection kept across
  refreshes; codability shown and enforced; apply a code; remove one coding after explicit confirmation.
- Each quotation shows its codes ("Códigos: …" / "Sin código") in export order; coded quotations of the selected code
  (this code only) with cross-document navigation by id (double-click, Enter or "Ir a la cita"); stale navigation
  replies discarded.
- Acting author (a provenance label, not an identity).
- Worker: one session-owning thread; exclusive change requests, busy indicator, request lifecycle log, project
  generations; closing lets the running operation finish, closes the session on its thread and releases the lock.

## 7. Exports and limitations [verified]
- **Coded quotations** (`interchange/coded_quotations.py`): `.md`, `.csv`, `.txt`; one record per coding; exact
  snapshots and code-point ranges; uncoded quotations counted, not exported.
- **Codebook** (`interchange/codebook.py`): `.txt`, `.md`, `.csv`; every code with metadata and **direct** coding counts;
  AspicioQDA's own format, **not** REFI-QDA `.qdc`.
- Both: one read transaction; deterministic bytes (no timestamps); new files only (never overwrite), owned partial file
  removed on failure, never inside backup/recovery folders; content-free errors; privacy notice.
- CSV: UTF-8 **without BOM**, comma, CRLF; Spanish-locale Excel needs the import wizard. The apostrophe formula guard
  (`celdas_protegidas`) is a mitigation only; it can be lost when a spreadsheet re-saves the file.
- Not implemented: XLSX, memo export, REFI-QDA package, "export original".

## 8. Commands [verified]
- Full gate (source scan, research-baseline manifest, ruff format/check, mypy strict, import-linter, pytest):
  `.venv\Scripts\python.exe -I tools\check.py`
- Subsets: `.venv\Scripts\python.exe -I -m pytest -q tests/app tests/ui`; `.venv\Scripts\python.exe -I -m mypy`.
- Source rule: `.py` files may contain no literal non-ASCII except `§` (write `\uXXXX` escapes); `tempfile` is forbidden
  in `src`. Some editing tools turn written escapes into literal characters; re-check with the gate.

## 9. Last verified results [verified at this closeout]
- Gate: all 7 steps pass; **1387 passed, 2 skipped**; 8 contracts kept.
- Known skips (environment): `tests/storage/test_location.py:285` and `tests/storage/test_locking.py:391` need the
  Windows symbolic-link privilege.
- Stage 4 fault-campaign evidence: `docs/evidence/stage-4/STAGE4_EVIDENCE.md`.

## 10. Manual verification outstanding [verified as not done]
- Real file dialogs (new/open/import/export/codebook), the colour picker and list dialogs were scripted in smoke runs,
  not clicked by a person.
- Excel and LibreOffice opening both CSVs (locale separators, multi-line cells, formula cells after re-saving).
- Screen-reader (Narrator) and keyboard-only pass of the tree, lists and dialogs; highlight contrast.
- Journeys J1–J3 by a person (they need features not built yet).

## 11. Release-readiness blockers [verified as open]
- No installer/packaging; the LGPL checklist (`docs/roadmap/LGPL_COMPLIANCE_CHECKLIST.md`) is unchecked; no CI.
- UI strings are plain Python strings, not yet through the Qt translation mechanism (UX_WORKFLOWS §5, MVP A13).
- No backup restore or retention UI (A1); no recovery UI; no About dialog with the privacy statements (PRIVACY_SECURITY §2).
- Name/trademark check and the research workspace's legal review are open (ROADMAP "Before institutional rollout").

## 12. Remaining approved MVP scope [verified against `docs/product/MVP_SCOPE.md` §2]
Tier A still open: multi-file import (A2), DOCX (A3), click-to-list at a position (A4), quotation comment/delete (A5),
code delete policy and the `Ctrl+K` picker (A6), document groups and typed attributes (A7), memos (A8, needs a schema
migration), retrieval with subcodes and filters (A9), search (A10), comparative retrieval (A11), XLSX, memo and REFI-QDA
exports (A12), i18n (A13), privacy items (A14), journeys J1–J3 (A15). Tier B/C/D unchanged.

## 13. Stage 6 starting point [recommendation; decision needed]
- **The repository defines no "Stage 6".** `docs/roadmap/ROADMAP.md` uses milestones M0–M7; "Stage N" is the M1 work
  sequence in commit history. Two existing references compete with the proposal below:
  1. `docs/research-baseline/PROVENANCE.md` earmarks the ~2 MB synthetic transcript for "viewer hardening tests
     (Stage 6a)", to be copied or regenerated with approval.
  2. M1's roadmap row still lists "CI with lint/type/tests, installer smoke build", which are not done.
- Proposal (Stage 5.9 report): **retrieval by code including subcodes** (MVP A9; ROADMAP M5, i.e. ahead of milestone
  order but inside accepted scope, read-only, no schema change). It completes journey J1 step 5 (minus the attribute
  filter, which needs A7). Suggested contract, for approval:
  - one read transaction; the selected code plus, optionally, all descendants (from the stored hierarchy; a cycle or
    missing parent refuses, as in the codebook export);
  - **one result per quotation** (no duplicates), each listing every matching coding (coding id, code id, code name) and
    whether the match is *direct* (the selected code) or via a *subcode*; counts reported separately (direct, via
    subcodes only, distinct total);
  - order as today (document listing order, then position, then id); quotation ids, offsets and snapshots unchanged;
  - UI: an "Incluir subcódigos" toggle on "Citas codificadas"; navigation and removal unchanged.
- The user should choose between this, M1 closure (CI + installer smoke build, which also needs the LGPL inventory) and
  Stage 6a viewer hardening before work starts.

## 14. Read first
1. `CLAUDE.md`
2. this file
3. `docs/product/MVP_SCOPE.md`, `docs/product/UX_WORKFLOWS.md`, `docs/roadmap/ROADMAP.md`
4. `docs/architecture/ARCHITECTURE.md`, `docs/architecture/DATA_MODEL.md`, `docs/architecture/UNICODE_CONTRACT.md`,
   `docs/architecture/PRIVACY_SECURITY.md`
5. `docs/decisions/ADR-001-stack.md` … `ADR-007-source-bytes.md` (ADR-004 is long; read A5b, Backups and D8)
6. Code: `src/aspicioqda/app/{session,commands,queries,exports}.py`, `src/aspicioqda/storage/repo.py`,
   `src/aspicioqda/ui/{worker,main_window,code_tree,text_bridge,messages}.py`, `src/aspicioqda/interchange/*.py`
7. Tests as examples: `tests/app/test_app_codebook.py`, `tests/ui/test_ui_coding_navigation.py`,
   `tests/storage/test_repo.py` (guard test), `tests/ui/conftest.py` (scripted prompts), `tools/check.py`
