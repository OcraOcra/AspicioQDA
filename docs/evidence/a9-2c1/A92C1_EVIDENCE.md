# A9.2c1 evidence: retrieval panel integration and request freshness

Status: **implemented; final gate passed (section 9).** Branch `m1/a9`, on `e1ae8f9b91cef60906e9597abfb8d2b45cff5853` (A9.2b); written
2026-11-10. Scope is A9.2c1 only: the main window owns a session-only retrieval filter, opens the A9.2b `RetrievalFilterDialog` from
the "Citas codificadas" panel, and submits `LoadFilteredCodeRetrieval` under the existing Stage 6b.2 `_retrieval_seq`. No worker,
dialog, application, domain, storage, schema, migration, dependency, ADR or MVP-scope change. Synthetic data only. Nothing pushed,
merged or rebased. Metadata-change synchronization and reference pruning are **A9.2c2** (section 10).

## 1. Verified baseline
| Check | Result |
|---|---|
| `git rev-parse HEAD`, branch, `git status --porcelain` | `e1ae8f9b91cef60906e9597abfb8d2b45cff5853`, `m1/a9`, empty |
| `.venv\Scripts\python.exe -I tools\check.py` on the untouched tree (run to completion before any file was edited) | exit 0, 8 of 8 PASS: pytest **2387 passed, 2 skipped**, large **72 passed**, import-linter **8 contracts kept**, mypy clean (174 source files), ruff format/check clean |

## 2. Changed files
| File | Change |
|---|---|
| `src/aspicioqda/ui/main_window.py` | retrieval-filter state, panel heading row, options lifecycle, filtered retrieval, presentation; `Prompts.choose_retrieval_filter` (protocol and `QtPrompts`, which delegates to `RetrievalFilterDialog.ask`) |
| `src/aspicioqda/ui/messages.py` | user-facing text only (summary, counts, error sentence, action names) |
| `tests/ui/conftest.py` | **additive** (11 lines): `FakePrompts.choose_retrieval_filter`, `retrieval_filter_choices`, `retrieval_filter_offered`. Needed because the `Prompts` protocol gained a method and mypy (strict) refused `FakePrompts` and its subclass `RealDialogPrompts`. No existing test or helper changed. |
| `tests/ui/test_ui_a92c1_retrieval_filter.py` | new, 52 tests |
| `docs/evidence/a9-2c1/A92C1_EVIDENCE.md` | this file |

`worker.py`, `filter_dialog.py`, `app/`, `domain/`, `storage/` and every existing test file are untouched (`git diff --stat`, section 9).

## 3. Retrieval-filter state ownership
- `MainWindow._retrieval_filter: RetrievalFilter`, starting as `EMPTY_RETRIEVAL_FILTER`; `_retrieval_filter_state` (`ready`, `pending`,
  `failed`; meaningful only while criteria are set); `_retrieval_options_seq`.
- **Session only**: never written. A test applies and clears criteria and checks that only `LoadRetrievalFilterOptions`,
  `LoadFilteredCodeRetrieval` and `LoadCodeRetrieval` were submitted (no member of `CHANGES`) and that the project file keeps its exact bytes.
- **Reset** in `_project_closed` and `_project_opened` (`_reset_retrieval_filter`): criteria empty, state `ready`, options sequence advanced, summary cleared.
- **Kept** when the selected code or the "Incluir subcódigos" toggle changes (`_code_selected` and `_include_subcodes_toggled` touch only the sequence and the panel).
- **Independent of the navigator**: the A7.6 state (`_filter`, `_filter_state`, `_filter_options*`, `_filter_results_seq`) is not read or written by
  any new code; the dialog is offered the retrieval criteria, never the navigator's, and nothing is copied either way (test: both filters set, cleared and compared, in both directions).

## 4. Request and response contracts
| Request | Reply | Applied only if |
|---|---|---|
| `LoadRetrievalFilterOptions()` | `RetrievalFilterOptions` | `seq == _retrieval_options_seq`, project open, window not closing (project generation is checked by `_on_reply` as for every request) |
| `LoadCodeRetrieval(code, include)` (criteria empty) | `CodeRetrieval` | unchanged from Stage 6b.2, plus `_retrieval_filter == EMPTY` |
| `LoadFilteredCodeRetrieval(code, include, criteria)` (criteria non-empty) | `FilteredRetrieval` | `seq == _retrieval_seq` **and** selected code, toggle and `_retrieval_filter` still equal the request's, **and** the reply says what was asked (`criteria`, `code_id`, `include_subcodes`) |

- `_retrieval_is_current(code, include, seq, criteria=EMPTY)` gained the criteria comparison; its existing signature and the existing handlers `_coded_loaded(code, include, seq, value)` and `_retrieval_failed(...)` are unchanged (existing tests monkeypatch and call them).
- The unfiltered path is the same code as before. The list-filling loop moved into `_fill_coded`; the unfiltered counts text is the same call.
- `_reload_coded` picks the request kind from the criteria current at that moment; every caller (selection, toggle, coding change, code edit or move) goes through it, so a coding change with an active filter refreshes the filtered retrieval.
- Obsolete replies return `False`, so `request_log` records them as `discarded` (for errors too).
- A reply that does not say what was asked (wrong criteria, code or toggle) is never shown: the panel is cleared and an error is shown. It cannot happen with the current worker; it keeps a wrong reply from being turned into another one.

## 5. Options request
`open_retrieval_filter_dialog` advances `_retrieval_options_seq` and submits `LoadRetrievalFilterOptions`; only the newest reply opens the dialog, which is
given that one DTO and the criteria **current when the reply arrives**. Cancel or an unchanged answer changes nothing and submits nothing (accepting the very same criteria after a failure retries). An options error of the newest request shows the error and leaves the criteria; an older one is discarded. Tests: older success after a newer request (no dialog, logged `discarded`); older error then newer error (only the newer shows); project closed before the reply (both delivery orders, no dialog, also not after reopening); criteria changed while the request was on its way (the dialog is offered the new criteria and the reply changes nothing by itself); a failed options request leaves criteria and panel alone.

## 6. Freshness evidence
The `Trace` (as in `test_ui_code_tree_integrity.py`, extended to both retrieval request kinds) records every submission and, for **each delivered reply**, the whole panel before and after (code, toggle, criteria, state, ids, rows, counts, banner, selection, summary). `violations()` is the list of replies that changed the panel after a newer retrieval or a closure was submitted; every scenario asserts it is empty. Replies are held on the worker side and delivered one by one in three orders (oldest first, newest first, one in the middle last); the coding-change scenario lets the event loop deliver and the Trace watches.

| Scenario | Where checked |
|---|---|
| Code A → B → A (filter active) | `test_filtered_code_a_b_a_...` ×3 orders; 2 replies `discarded` |
| Filter A → B → A | `test_filter_a_b_a_...` ×3 orders |
| Toggle off → on → off (→ on → off) | `test_toggle_off_on_off_with_a_filter_...` ×3 orders |
| Filtered → unfiltered → filtered (same criteria as the first) | `test_filtered_unfiltered_filtered_...` ×3 orders |
| Repeated identical request | `test_a_repeated_request_with_identical_criteria_...` ×3 orders: exactly one reply (the newest) changes the panel |
| Coding change then refresh | `test_a_coding_change_then_a_refresh_...` (the older reply, computed before the change, changes nothing; final list has the new coding) |
| Project close with pending replies | `test_closing_the_project_with_a_filtered_reply_pending_...`, closure first and last |
| Stale error after newer success | `test_a_delayed_stale_error_after_a_newer_success_...` (panel snapshot identical) |
| Stale success after newer error | `test_a_delayed_stale_success_after_a_newer_error_...` (stays empty and `failed`) |
| Stale unfiltered reply under an active filter | `test_a_stale_unfiltered_reply_never_shows_under_an_active_filter` |

**Mutation check** (reverted): removing the `seq == self._retrieval_seq` term from `_retrieval_is_current` made 11 of these tests fail (the A→B→A, toggle, repeated, filtered→unfiltered→filtered and coding-change scenarios), so they do detect a missing latest-wins rule. Not run for every other guard.

## 7. UI states and count semantics
All figures come from the result DTO (`FilteredRetrieval` and its `CodeRetrieval`), never from the rows (a test shows 2 rows and "2 de 6" side by side).
- **No filter**: the Stage 6b panel text, byte for byte (`Citas: 3 · Codificaciones: 3`, and with subcodes `Citas: 6 (directas: 3; solo por subcódigos: 3) · Codificaciones coincidentes: 7`); summary empty; requests are `LoadCodeRetrieval` only.
- **Active, ready** summary: `Filtro activo: 1 documento, 1 grupo, 1 atributo` (counts of criteria, never names, so it cannot go stale); tooltip and accessible name `Filtro de citas activo: …`.
- **Counts** (off): `Citas con filtro: 2 de 3 sin filtro · Codificaciones: 2 · Documentos en el filtro: 2 de 3`; (on): `Citas con filtro: 4 de 6 sin filtro (directas: 2; solo por subcódigos: 2) · Codificaciones coincidentes: 5 · Documentos en el filtro: 2 de 3`. = filtered total of unfiltered total for the same code and toggle; direct vs subcode-only; matching codings; `documents_in_scope` of `documents_total`.
- **Empty valid result** (a group with no members, or a code with no codings): `Ninguna cita cumple el filtro.` in front of the same counts; no error banner; state `ready`.
- **Pending**: summary `Filtro activo: actualizando…`; list and counts are empty while the answer is on its way (nothing of the old criteria stays).
- **Failed** (a group that does not exist, in the test): list and counts cleared, banner `refusal` or `error` with the reason followed by `No se pudo aplicar el filtro de citas; no se muestran citas sin filtrar. Quite o corrija el filtro.`, summary `Filtro activo: error`, the clear action stays enabled. A test asserts no `LoadCodeRetrieval` was submitted instead. The next selection of a code, or a changed filter, asks again; clearing restores the unfiltered panel.
- **Navigation**: a returned quotation (an astral character, then another document) navigates to its stored code-point range (UTF-16 `(4, 6)` and `(0, 3)`), the list is left as it was, and a quotation of a document outside the filter is not offered. Highlighting and the viewer are untouched.

## 8. Geometry
Measured offscreen at 1024×576 with the same project, at HEAD (`git archive`, scratch copy) and with the change (scratchpad script, not in the repository):

| | HEAD | final |
|---|---|---|
| splitter sizes | 274 / 860 / 274 | 274 / 860 / 274 |
| text viewport width | 844 | 844 |
| minimum hints window / central / outer / inner / navigator / right column | 920×571, 920×517, 902×449, 594×335, 258×319, 258×335 | identical, in unfiltered, filtered, include-on and include-off states |

Two earlier designs were measured and rejected: a heading row with a plain `ElidedLabel` and a normal button made the row 7 px taller (window minimum height 578 instead of 571); one with a natural-width title and the button made the right column's *preferred* width 350 instead of 274, which narrowed the text viewport by 76 px (the minimum-width tests alone did not catch it). The final row keeps the title's height exactly and sits in a container whose size policy is `Ignored` horizontally, so it adds nothing to the preferred or minimum width. At narrow widths the title and the summary are elided (the offscreen font makes "Citas codificadas" elide at the default column width; at the real font it fits).

Tests: widths of every hint equal with and without the row at the three A7.6 sizes (1024×576, 1100×520, 1280×720), preferred width equal, splitter sizes equal, the row is exactly the old title label's height; applying, changing and clearing criteria never changes the window size, the text viewport or any hint; a very long summary changes nothing; the summary is a fixed-height elided line with the whole sentence as tooltip and accessible name. **Not measured**: the error banner at a narrow width (a wrapped banner is existing behaviour of the banner, as with the Stage 6b hierarchy refusal) and a native Windows platform run.

## 9. Regression results and full gate
- Every existing UI test passes unchanged (A7.6 filters and geometry, Stage 6b retrieval, 6b.1/6b.2 freshness, A9.2a worker, A9.2b dialog): `tests/ui`: 334 existing tests pass unchanged alongside the new ones (checked separately before the last two new tests were added, and again inside the full gate).
- `tests/ui/conftest.py` is the only shared test file touched (additive, section 2). Golden expectations were not touched.
- Final gate (`.venv\Scripts\python.exe -I tools\check.py`, run once more after the last test was added): exit 0, 8 of 8 PASS: pytest **2439 passed, 2 skipped** (2387 baseline + 52 new), large **72 passed**, import-linter **8 contracts kept, 0 broken**, mypy clean (175 source files), ruff format/check clean, source scan and research-baseline check pass. Same 2 environmental skips as the baseline.

## 10. Limitations and prerequisites for A9.2c2
Not implemented here, by design:
1. **No metadata-change hook.** A change to a document, group, attribute or membership does not refresh an active retrieval filter, and the options are only read when the dialog is opened. A9.2c2 must reuse the A7.6 pattern (`_filter_inputs_changed`, its stale flag) for `_retrieval_filter` and `_retrieval_options_seq`.
2. **No pruning.** If a selected group or attribute is deleted, or a document is gone, the next filtered retrieval fails closed (`REFERENCE_NOT_FOUND` shown as an error, filter shown as active, nothing unfiltered) until the person edits or clears the filter. The dialog lists such references under *Ya no existen*, checked, and keeps them. A9.2c2 decides, explicitly and with a message, what to prune (`RetrievalFilter.restricted_to`). Only an unknown *group* was exercised through the window; unknown documents and attributes take the same worker path and are covered at application level by A9.1c/A9.2a.
3. **Summary shows counts of criteria, not names**, because the window does not keep options between dialogs; names can be added when A9.2c2 keeps the options fresh.
4. The real dialog is not driven through the window (the prompt is scripted); one test checks that `QtPrompts` builds `RetrievalFilterDialog`, hands it the options and criteria and returns its answer (modal loop replaced). The dialog itself is A9.2b's.
5. The filtered counts line is longer than the unfiltered one and wraps in a narrow panel like the existing counts label; the minimum hints do not move (section 8).
6. Two corrections made during the work, both before anything was committed: a hand-written script converted three files to CRLF (restored to LF; the diff is the intended one), and an assertion about the UTF-16 position of an astral character was off by one in the test, not in the code.
