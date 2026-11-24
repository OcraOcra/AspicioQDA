# A9.4: export of the retrieval shown in "Citas codificadas": evidence

Status: **ACCEPTED WITH EXPLICIT LIMITATIONS (section K).** Implemented, remediated after a first independent audit that returned REJECT (section J), and accepted after a second one (section K). Earlier status lines below are kept as history: (First-round status: implemented, awaiting the independent audit.) Synthetic data only; no real project was opened.
(First-round note: not accepted by the implementer; accepted since, section K.) A9 as a whole is still not complete (centre-area tab, names in the filter summary,
comparative retrieval A11 and the rest of the A9 acceptance remain).

## A. Baseline

| Item | Value |
|---|---|
| Repository / branch | `C:\Users\marco\Projects\AspicioQDA` / `m1/a9` |
| HEAD at start | `e5a400467d50dd333ba5ee0d5d3f9a2e6f048186` (the expected baseline), tree clean |
| Python / PySide6 | 3.15.2 (`.venv`) / 6.12.0 |
| Authorization | The user approved A9.4 "as proposed" and authorized a narrowly scoped `UX_WORKFLOWS.md` entry |

## B. Selected increment and rationale

`docs/product/MVP_SCOPE.md` (A9 status note), `ARCHITECTURE.md` and the A9.2d/A9.3d records list "export of a filtered
retrieval" as open without ranking it against the centre-area tab or the filter-summary names. It is the missing step
of journey J1 (retrieve by parent code filtered by `sector`, then export), needs no schema change or dependency, and
reuses the Stage 5.5 renderers and safe file publication. The user chose it.

## C. Requirements and acceptance criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| AC1 | The command **Exportar citas mostradas...** is in the panel (Filtros menu and the list's context menu) | PASS | `test_the_command_is_in_both_menus_and_nowhere_else` |
| AC2 | The export represents the shown retrieval: code, subcode toggle, filter, quotation ids, matching codings, direct/subcode, counts | PASS | SQL-oracle tests (below); window tests compare the file with the panel's ids and order |
| AC3 | Distinct exported quotation ids equal the retrieval's, in order | PASS | `assert_matches_oracle` (3 formats), `test_every_quotation_id_returned...` |
| AC4 | CSV: one row per matching coding, stable quotation/code/coding ids; Markdown and text: one section per distinct quotation listing the matching codings and direct/subcode | PASS | `test_a_quotation_with_two_matching_codings_has_two_csv_rows_and_one_section` |
| AC5 | No unrelated coding relationship and no filtered-out quotation | PASS | `test_unrelated_codings_and_quotations_are_never_exported`, `test_a_filtered_out_document_never_appears` |
| AC6 | Exact stored Unicode (NBSP, U+2028, U+2029, NFD, astral, ZWJ), deterministic order | PASS | `test_the_stored_unicode_text_is_exact_in_all_three_formats`, determinism and reopen test |
| AC7 | Stale or failed retrieval never exports; never falls back to unfiltered data | PASS | 5 app stale tests, 3 failure tests, 3 window tests |
| AC8 | Empty result is an explicit normal outcome; cancel creates no file | PASS | `test_an_empty_retrieval...`, `test_cancelling_the_destination...` |
| AC9 | Stage 5.5 export unchanged | PASS | existing 5.5 tests green; byte-identical renderers (section F) |
| AC10 | No XLSX, dependency, migration or unrelated UI change | PASS | see section G |

## D. Design decisions (made before implementing)

1. **One source, re-read in one transaction.** The window sends the worker what it displays (`ShownRetrieval`: code,
   toggle, criteria, ordered quotation ids with their matching coding ids, counts). The worker runs the same retrieval
   (`retrieve_filtered_in`, the existing code made callable inside a read transaction the caller holds), reads every
   extra fact (project, authors, revisions, quotation and coding metadata, names for the filter) in that same
   transaction and **refuses** the export if the fresh result differs in anything that was displayed. The export
   therefore equals what the person saw or does not happen; nothing is built from the window's own lists.
2. **An empty filter uses the filtered path.** `retrieve_filtered` with no criteria returns the quotations of
   `retrieve_by_code` (documented in `app.retrieval`); the tests compare both against the oracle.
3. **CSV columns.** The first 21 columns are exactly the Stage 5.5 columns (same names and order). Six are appended:
   `coincidencia` (`directa`/`subcodigo`), `profundidad_subcodigo`, `ruta_codigo` (display aid, ` > ` joined; `codigo_id`
   is the stable reference), `codigo_seleccionado_id`, `incluye_subcodigos`, `filtro_activo` (`si`/`no`, ASCII). The
   filter description and counts are not repeated per row (CSV has no place for them); Markdown and text carry them. *(Superseded by J.5: a seventh column, `criterios_filtro`, now carries the filter.)*
4. **Empty result writes no file** (as `NothingToExport` in 5.5), and no destination dialog is shown for a shown empty
   result.
5. **Stale refusal refreshes the panel**, so the next export attempt works from a current list.
6. **Shared helpers made public without changing behaviour:** in `coded_quotations.py` `MarkdownWriter`, `TextWriter`,
   `position_text`, plus `protect_cells` and `base_csv_cells` extracted from `_csv_row`.

## E. Implementation summary and files

| File | Change |
|---|---|
| `src/aspicioqda/app/retrieval_export.py` (new) | `ShownRetrieval`, `shown_retrieval`, `RetrievalExport` snapshot, `retrieval_export` (same-transaction read, staleness check, snapshot/hash verification as in `coding_export`) |
| `src/aspicioqda/interchange/retrieval_export.py` (new) | Markdown, CSV and text renderers, `export_retrieval`, outcomes |
| `src/aspicioqda/app/retrieval.py` | `_retrieve` split into `_retrieve` and `_retrieve_in`; new `retrieve_filtered_in`; behaviour unchanged |
| `src/aspicioqda/interchange/coded_quotations.py` | public names and two extracted helpers (behaviour unchanged) |
| `src/aspicioqda/ui/worker.py` | `ExportRetrieval` request |
| `src/aspicioqda/ui/main_window.py` | `_retrieval_shown`, `action_export_retrieval`, `export_shown_retrieval`, handlers, prompt `retrieval_destination`, `ExportRetrieval` in `CHANGES` |
| `src/aspicioqda/ui/messages.py` | Spanish texts and `retrieval_export_*` functions |
| `docs/product/UX_WORKFLOWS.md` | new paragraph; the "still to come" sentence of A9.2 no longer lists this export |
| `tests/app/test_app_retrieval_export.py` (new), `tests/ui/test_ui_a94_retrieval_export.py` (new) | 40 + 14 tests |
| `tests/ui/conftest.py` | `FakePrompts.retrieval_destination` |
| `tests/ui/test_ui_a92c1_retrieval_filter.py`, `test_ui_a92f_retrieval_details.py` | three menu-position assertions updated because the menus gained one trailing entry; behaviour asserted unchanged |

## F. Tests and results (actual)

| Command | Result | Exit |
|---|---|---|
| `pytest tests/app tests/meta tests/unit` + 18 neighbouring UI files (export, codebook export, retrieval, A9.2a-f, A9.3c1/c2b2, window, interaction, coding navigation, codebook, A7 integration), `-m "not large"` | 1715 passed, 42 deselected (large), 287 s | 0 |
| Final re-run after the last edits: the 2 new files, A9.2c1, A9.2f, 5.5 export (app and UI), `tests/meta` | 224 passed, 67 s | 0 |
| `ruff format --check .` / `ruff check .` | 272 files formatted / all checks passed | 0 / 0 |
| `mypy --config-file pyproject.toml` (strict) | no issues in 203 files | 0 |
| import-linter (the command of `tools/check.py`) | 8 contracts kept, 0 broken | 0 |

* **SQL oracle:** plain read-only `sqlite3`, recursive CTE with depth, `IN`/`EXISTS`/`NOT EXISTS`, `ORDER BY`; no production
  retrieval or filter function is called. Compared: unfiltered, 6 codes x subcodes on/off (including a category);
  5 hand-made filters x 2; a seeded campaign (seed 20261123) of 60 random code/toggle/document/group/attribute
  combinations that reached subcodes on and off, filtered and unfiltered, empty and non-empty. Per combination the CSV
  rows (quotation, coding, code, depth, kind), the Markdown sections and the text sections were compared.
* **Unicode:** exported text equals the stored `text_snapshot` for NBSP, U+2028, U+2029, NFD vs NFC, astral and ZWJ
  characters in CSV (one protecting apostrophe removed), Markdown (fenced block) and text (delimited block); a code
  name with U+2028 and edge spaces round-trips.
* **Mutation checks (temporary, reverted):** disabling the staleness comparison, not clearing `_retrieval_shown`, and
  swapping direct/subcode in the CSV each made tests fail.
* **Stage 5.5 byte check (one-off script, not kept in the repo):** the HEAD version of `coded_quotations.py` and the
  current one render the same snapshot to identical text in Markdown, CSV (2 protected cells) and text.
* The existing a92f process abort (`0xC0000409`) and the storage handle anomaly noted in A9.3e did not occur in these runs;
  they are not explained and are not claimed fixed. The full `tools/check.py` gate (including the 85 large tests) was
  **not** run.

## G. Known limitations and not done

* Not verified: a physical-keyboard or screen-reader pass of the new menu entry; native Windows (non-offscreen) run;
  the real `QFileDialog` (scripted in tests).
* The CSV has a filter flag but not the filter's description.
* **Stale documents that I was not authorized to change:** `MVP_SCOPE.md` (A9 status note) and `ARCHITECTURE.md` ("Not
  implemented ... export of a filtered retrieval") still list this export as open.
* Worker-side verification re-reads the quotation revisions' full text (as the 5.5 export does); no large-project
  benchmark was run for this command.
* Not implemented, by instruction: centre-tab restructure, filter-summary names, comparative retrieval, XLSX.

## H. Git status

Uncommitted, on `m1/a9` at `e5a4004`. Modified: 9 files (section E). New: 4 files plus this record. No branch, commit,
push, dependency or migration.

## I. For the independent audit

1. The staleness comparison `_same_as_shown` and whether the refresh after a refusal can mask a defect.
2. Public renames and extractions in `coded_quotations.py`: confirm the 5.5 bytes are unchanged on a corpus of your own.
3. The CSV contract choice (21 shared columns, six appended) versus a separate column set.
4. That `ruta_codigo` (` > ` join) is acceptable as a display aid next to the stable ids.
5. Whether three menu-position assertions in older tests were adjusted legitimately.
6. Whether a large-project timing check is required before acceptance.


## J. Independent Codex audit and remediation (round 1)

**Original independent verdict: REJECT** (five findings). The sections A to I above record the implementation as it was
audited; they are kept as they were except where a statement was wrong, which is corrected in J.7. This section records
the remediation. A9.4 is **not** independently accepted; it awaits a re-audit.

### J.1 Baseline of the remediation

`m1/a9` at `e5a400467d50dd333ba5ee0d5d3f9a2e6f048186`, worktree as left by the first A9.4 round (uncommitted). The
unrelated `.claude/settings.local.json` is untouched and not staged.

### J.2 Findings and fixes

| ID | Sev. | Confirmed | Fix |
|---|---|---|---|
| A94-01 | HIGH | Yes: `export_shown_retrieval` captured the shown result, opened the modal destination dialog (the event loop keeps running under it) and submitted the captured result after it returned. | The eligibility is one predicate, `MainWindow._exportable_retrieval()` (project open, not closing, no change pending, no code-tree or retrieval request on its way, no filter reconciliation, selected code, toggle and criteria equal to the shown result's, filter state ready). After the dialog returns the window checks the project generation and that the predicate still returns **the same object**; otherwise the destination is discarded, nothing is submitted, no other retrieval is exported, and the banner says (`RETRIEVAL_EXPORT_SUPERSEDED`) that the citas changed while the destination was being chosen. |
| A94-02 | HIGH | Yes: the comparison covered quotation ids, matching coding ids and four counts, not code names, depth, path, kind or the quotation's own data. | `ShownRetrieval` now carries the whole `CodeRetrieval` the panel was built from (and the filtered counts, now four). `_same_as_shown` compares it to the fresh result by dataclass equality: selected code (id, name, codability, descendants), every quotation (anchor, snapshot, comment, **all** its codings with names) and every matching coding (code id, name, direct/subcode, depth, path), plus the counts. It is still the same single read transaction; no second snapshot. |
| A94-03 | MED | Yes: `_reload_coded` (coding added or removed) and `_reload_codes` (code-tree refresh) left the old result exportable while the refresh was queued. | `_reload_coded` and `_reload_codes` clear `_retrieval_shown` and update the actions at once; the predicate also refuses while a `LoadCodes`, `LoadCodeRetrieval` or `LoadFilteredCodeRetrieval` request is pending. The previous rows are not hidden or repainted; they are simply not exportable until the new reply is applied, which sets `_retrieval_shown` again. |
| A94-04 | MED | Yes: the CSV had `filtro_activo` only. | New last column `criterios_filtro` (section J.5). |
| A94-05 | LOW | Yes: the refusal said the list "se ha actualizado". | New text: the citas "se están buscando de nuevo" and the person should export again when they are shown; if the follow-up retrieval fails, its own failure message replaces it and the command stays disabled (tested). |

### J.3 Files changed in the remediation

`src/aspicioqda/app/retrieval_export.py` (`ShownRetrieval`, `ShownCounts`, `_same_as_shown`),
`src/aspicioqda/interchange/retrieval_export.py` (`criterios_filtro`, `filter_criteria_json`),
`src/aspicioqda/ui/main_window.py` (`_exportable_retrieval`, `_RETRIEVAL_READS`, invalidation in `_reload_coded` and
`_reload_codes`, post-dialog check, `_update_actions`), `src/aspicioqda/ui/messages.py` (two texts),
`tests/app/test_app_retrieval_export.py`, `tests/ui/test_ui_a94_retrieval_export.py`, `tests/ui/conftest.py`
(`retrieval_destination_hook`), `docs/product/UX_WORKFLOWS.md`, this file. `coded_quotations.py` (Stage 5.5) was not
touched in this round.

### J.4 Regression tests added (all new tests were checked to fail against the pre-correction behaviour)

Application level (`tests/app/test_app_retrieval_export.py`): `test_a_panel_that_differs_in_any_part_is_refused` (19
forged displays: another code name, depth, path, kind, code, comment, snapshot, range, coding set, counts, order,
toggle; plus each filtered count), `test_a_renamed_code_with_the_same_ids_and_counts_makes_the_snapshot_stale` and
`test_a_reparented_code_changes_depth_and_path_with_the_same_ids_and_counts` (real `edit_code` / `move_code`),
`test_another_coding_on_a_displayed_quotation_makes_the_snapshot_stale` (real `apply_code`),
`test_a_changed_quotation_comment_with_the_same_membership_makes_the_snapshot_stale`,
`test_an_unchanged_snapshot_still_exports_in_every_format`, and six `criterios_filtro` tests (empty without a filter,
JSON with one, different filters with identical rows are distinguishable, document/group/attribute round trip with
canonical values including a no-break-space value and the missing-value flag, determinism and unchanged rows against the
SQL oracle, a formula-like group name).
Window level (`tests/ui/test_ui_a94_retrieval_export.py`): four modal-dialog tests (a selection change under the dialog,
the auditor's delayed `LoadCodes` reply applied under the dialog using the `Held` reply-holding pattern, closing the
project under it, a change submitted under it) and one that an unchanged re-selection still exports; four pending-refresh
tests with held replies (coding added, coding removed, code-tree refresh through `EditCode`, selection / toggle / new
filter), each asserting the command is disabled while the reply is held and enabled after it is applied; three tests for
the refusal wording and a failing follow-up retrieval.

**Revert check (temporary mutations, restored afterwards):** removing the post-dialog check made 4 of the 4 modal tests
fail; restoring the old id-and-count comparator made 5 app tests fail (all the same-id cases); removing the invalidation
in `_reload_coded`, `_reload_codes` and the pending check made 3 of the 3 refresh tests fail.

### J.5 CSV contract after the remediation

Columns, in order: the 21 columns of the Stage 5.5 CSV (unchanged names and order, ending with `celdas_protegidas`), then
`coincidencia`, `profundidad_subcodigo`, `ruta_codigo`, `codigo_seleccionado_id`, `incluye_subcodigos`,
`filtro_activo`, **`criterios_filtro`**. One row per matching coding, unchanged.

`criterios_filtro`: **empty text when no filter is active**; otherwise one JSON object, the same on every row, written with
sorted keys, compact separators and characters as themselves: `{"atributos":[{"id","nombre","sin_valor","tipo",
"valores"}],"documentos":[{"id","nombre"}],"grupos":[{"id","nombre"}],"version":1}`. Lists are ordered by exact name
(code points), then id; `valores` are the exact canonical values selected, in code-point order; `sin_valor` is the
missing-value choice. Names, ids, types and values come from the export's own read transaction. The cell is a protected
column, but it always starts with `{`, so it can never start with a formula character. The CSV remains RFC 4180 with
CRLF.

### J.6 Verification (actual)

| Command | Result | Exit |
|---|---|---|
| `pytest tests/app/test_app_retrieval_export.py tests/ui/test_ui_a94_retrieval_export.py` (after the final edits) | 75 passed (50 + 25) | 0 |
| `pytest tests/app tests/meta tests/unit` + 21 neighbouring UI files (A9.4, 5.5 export, codebook export, retrieval, A9.2a-f, A9.3c1/c2b2/c2b3, window, interaction, coding navigation, codebook, code-tree integrity, A7 integration), `-m "not large"` | 1821 passed, 42 deselected (large), 439 s | 0 |
| `ruff format --check .` / `ruff check .` | 273 files formatted / all checks passed | 0 / 0 |
| `mypy --config-file pyproject.toml` (strict) | no issues in 203 files | 0 |
| import-linter (command of `tools/check.py`) | 8 contracts kept, 0 broken | 0 |
| Stage 5.5 renderers, HEAD version of `coded_quotations.py` against the current one, same snapshot (one-off script, not kept in the repository) | Markdown, CSV (2 protected cells) and text byte-identical | 0 |

The full `tools/check.py` gate and the `large` tests were not run; no native clipboard test was run.

### J.7 Corrections to earlier statements and remaining limitations

* Section F and the first audit overstated the staleness comparison ("everything the panel's rows and counts are built
  from"): it compared ids and counts only. The comparison now covers what J.2 describes.
* `UX_WORKFLOWS.md` attributed the refusal to overwrite to the file dialog. It is the export itself (the dialog does not
  ask for confirmation, the publisher refuses an existing file); corrected.
* `MVP_SCOPE.md` and `ARCHITECTURE.md` still list the export of a filtered retrieval as open. They are left unchanged on
  purpose: A9.4 is not marked complete before independent acceptance.
* The post-dialog check is conservative: a new reply that carries an identical result still replaces the object and
  discards the destination.
* The window keeps one complete `CodeRetrieval` in memory (the panel already holds its views); no large-project
  measurement was made.
* Still not verified: a physical-keyboard or screen-reader pass, a native Windows run of the new command, the real
  `QFileDialog` (scripted).

### J.8 Items for the re-audit

1. `_exportable_retrieval` and its use in `_update_actions` and after the dialog: is any path that replaces the panel
   left that neither clears `_retrieval_shown` nor leaves a pending read?
2. The equality in `_same_as_shown` against what the panel and the files show (document names are not part of the
   result: there is no rename-document command).
3. `criterios_filtro`: JSON shape, ordering and the choice of raw characters over `\uXXXX` escapes.
4. The three menu-position assertions adjusted in the first round (unchanged in this round).


## K. Acceptance closure

**Decision: A9.4 is accepted with explicit limitations.** Documentation-only closure; no executable code, test or
dependency changed in it.

### K.1 Independent verdicts (Codex audits)

| Audit | Verdict |
|---|---|
| First independent audit | **REJECT**: five findings A94-01 to A94-05 (section J.2) |
| Second independent audit, after the remediation of section J | **ACCEPT WITH EXPLICIT LIMITATIONS** |

Second audit, per finding: A94-01 (superseded export after the modal dialog) **resolved**; A94-02 (incomplete staleness
comparison) **resolved**; A94-03 (export enabled during a refresh) **resolved**; A94-04 (CSV filter traceability,
`criterios_filtro`) **resolved**; A94-05 (premature success wording) **partially resolved, nonblocking**. No confirmed
acceptance-blocking defect remains. The audit reviewed the substantive export and staleness corrections.

### K.2 Remediation performed

Section J records it: the single export-eligibility predicate and the check after the destination dialog, the full-result
comparison in the same read transaction, immediate invalidation when a refresh begins, the `criterios_filtro` CSV
column, and the reworded refusal. The first-round sections A to I are unchanged.

### K.3 Residual limitation of A94-05 (accepted, nonblocking)

A stale-result refusal starts a refresh and shows a message that the citas are being searched again. After the refresh
succeeds the message may stay on screen although the displayed result and the export eligibility are already correct.
This is a user-interface wording limitation only: the export is refused or allowed by the eligibility predicate, not by
the message. It was **not** corrected in this closure by decision; no executable code was changed.

### K.4 Test and static-check results (as recorded by the implementer; not re-run in this closure)

| Check | Result | Exit |
|---|---|---|
| A9.4 files (`tests/app/test_app_retrieval_export.py`, `tests/ui/test_ui_a94_retrieval_export.py`) after the last edit | 75 passed | 0 |
| `tests/app`, `tests/meta`, `tests/unit` and 21 neighbouring UI files, `-m "not large"` | 1821 passed, 42 deselected | 0 |
| `ruff format --check .` / `ruff check .` | 273 files formatted / all checks passed | 0 / 0 |
| `mypy` (strict) | no issues in 203 files | 0 |
| import-linter | 8 contracts kept, 0 broken | 0 |
| Stage 5.5 renderers (HEAD against current, same snapshot, one-off script) | byte-identical in all three formats | 0 |

These results come from the implementer's own runs. The independent auditor reported its conclusions; this record does
**not** claim that Codex itself executed the full pytest suite.

### K.5 What was not verified

* **No complete project-wide quality-gate run** (`tools/check.py`, including the 85 `large` tests) exists for the final
  tree; the runs above are targeted suites.
* **Native Windows and interactive UI:** the new command was exercised offscreen with a scripted destination dialog;
  no native Windows run, no real `QFileDialog`, no physical-keyboard pass and no screen-reader check.
* **Large-project performance:** no timing or memory measurement of the export or of the full-result comparison on a
  large project.
* The intermittent `test_ui_a92f_retrieval_details.py` process abort and the storage handle anomaly recorded in A9.3e
  remain unexplained and are not claimed fixed.

### K.6 Human acceptance decision

The project owner authorized acceptance of A9.4 with the explicit limitations of K.3 and K.5, and authorized one local
commit. The date of the decision is not recorded here (no reliable session metadata); none is invented.

### K.7 Scope of the acceptance

This accepts the A9.4 export only. **A9 as a whole is not complete:** the retrieval as a tab over the centre area, names
in the filter summary, comparative retrieval (A11) and the rest of the A9 acceptance remain open.
`docs/product/MVP_SCOPE.md` and `docs/architecture/ARCHITECTURE.md` were updated to say that the export is implemented
and accepted with explicit limitations, and nothing else in them was changed.
