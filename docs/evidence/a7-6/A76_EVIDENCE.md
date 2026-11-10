# A7.6 evidence: document-navigator group and attribute filters

Status of this document: evidence for Stage A7.6 only. It records what was built, how each approved rule is checked,
what was measured, what was found while checking and what is still open. Behaviour is specified in
`docs/product/UX_WORKFLOWS.md` (section 2, "Filtering the document list") and `docs/architecture/ARCHITECTURE.md`
section 3 ("Document-list filter"); this file does not restate them beyond the semantics table.

**Conclusion.** The accepted A7 statement "**Documentos** (list with groups and attribute filters)" is now implemented
and tested: query, application layer, worker requests, window workflow, dialog, session-only state, concurrency, geometry
and large-project navigation. Filtering the **coded-quotation retrieval** by document, group or attribute (A9) and
comparative retrieval (A11) are **not** started. No schema change, no migration, no dependency, no write method, no
change to `app/retrieval.py` or to the highlighting implementation.

## 1. Baseline

Branch `m1/a7`, HEAD `4c5dba469cbfe87167cb2e6a6d8845e55b5e5b0b`, clean tree, verified before any edit.

| Run | Result |
|---|---|
| `tools\check.py`, first run | source scan, baseline manifest, ruff format, ruff check, mypy, import-linter (8 contracts kept): PASS. pytest normal: **1979 passed, 1 failed, 2 skipped**; pytest large: **54 passed**. The one failure was `tests/storage/test_project_lock.py::test_refused_openings_leak_no_handles` (`227 <= 225` open process handles) |
| that test alone, five times | 5 of 5 passed |
| `pytest -q` over the whole tree (normal and large together), no concurrent work | **2034 passed, 2 skipped** (= 1980 + 54: the reported baseline, reproduced; the same two environmental skips: symbolic links need a privilege this account lacks) |

The handle-count failure is a timing-sensitive assertion in an existing test that does not touch A7.6 code; it did not
recur. It is reported, not hidden, and not "fixed".

Geometry baseline, measured on the commit before any change (`git archive` of `src`, scripts under the session scratch
folder; the numbers are in `min-size-hints-*-baseline.json`):

| Platform | Window min hint | Navigator min hint | Right column min hint | Inner splitter | Window at 1100 x 520 requested |
|---|---|---|---|---|---|
| offscreen | 920 x 571 | 258 x 314 | 258 x 337 | 594 x 337 | 1100 x 571 (clamped to the minimum height) |
| native Windows | 473 x 571 | 153 x 299 | 155 x 329 | 376 x 329 | 1100 x 571 |

## 2. Exact filter semantics (approved D1 to D9)

A filter = zero or more group ids + zero or more attribute conditions, at most one condition per attribute.

| Rule | Behaviour | Checked by |
|---|---|---|
| D1 groups | Several selected groups combine with OR; empty selection = no group restriction; a document in several selected groups appears once | `test_app_document_filters.py::test_one_group_and_overlapping_groups_return_each_document_once`, `test_unit` truth table, oracle |
| D2 attributes | Different attributes AND; several values of one attribute OR; groups AND attributes | `test_attributes_combine_with_and_values_of_one_attribute_with_or_groups_and_attributes_with_and`, truth table |
| D3 missing | Each condition may include **Sin valor** = no stored row; true, false and missing are three states; a missing-only condition is valid | `test_missing_false_and_true_are_three_distinct_states`, unit `test_missing_is_the_absence_of_a_row...` |
| D4 comparison | Exact equality of the stored canonical text only; no float, REAL, range, negation or approximation; a 28-digit decimal differs from its neighbour | `test_a_28_digit_decimal_is_compared_exactly...`, `test_dates_match_only_their_exact_iso_text`, `test_numbers_and_dates_compare_as_their_canonical_strings` |
| D5 text | Exact Unicode: case-, accent-, whitespace- and normalization-sensitive; NFC and NFD different; choices are the actual stored distinct values, never a free-form field; look-alike values are told apart in the label only | `test_text_matching_is_exact_for_nfc_nfd_whitespace_case_and_qt_sensitive_content`, dialog tests |
| D6 metadata | Filters hold ids; a rename keeps the condition and updates the label; a deleted group or attribute removes its condition explicitly with a banner and refreshes; unknown ids are `REFERENCE_NOT_FOUND`; non-canonical values are refused; a selected value nobody holds any more stays selected with count 0 | `test_unknown_group_and_attribute_ids_are_reference_not_found_never_ignored`, `test_non_canonical_filter_values_are_rejected_not_repaired` (12 cases), `test_renaming_a_group_keeps_its_condition...`, `test_deleting_a_referenced_group...`, `test_renaming_and_deleting_a_referenced_attribute`, `test_the_value_of_a_selected_choice_that_nobody_holds_any_more_stays_selected_and_can_be_unchecked`, `test_a_selected_value_that_vanished_is_kept_with_count_zero_and_matches_nothing` |
| D7 session | Session only: closing the project clears criteria, options and results; reopening starts unfiltered; nothing stored | `test_closing_the_project_clears_the_filter_and_reopening_starts_unfiltered`; no schema, setting or file is touched (diff) |
| D8 outside the filter | The open document that does not match stays visible, marked "— Fuera del filtro" (text), is not counted, is hidden again when another is chosen; navigation from coded quotations, group members and ordinary opening works; keyboard moves never land on a hidden row | `test_the_open_document_that_does_not_match_stays_visible_marked_and_is_not_counted`, `test_navigation_to_an_excluded_document_works_from_coded_quotations_and_group_members`, `test_keyboard_navigation_never_selects_a_hidden_row` |
| D9 out of scope | Not implemented: ungrouped-document filtering, ranges, negation, saved or persistent filters, retrieval filters, comparison, exports | diff review (section 12) |

## 3. Domain, storage and application contracts

- `domain/document_filter.py` (pure; no Qt, SQLite or network): `AttributeCondition(attribute_id, values: frozenset[str],
  include_missing)`, `DocumentFilter(group_ids: frozenset, conditions: tuple)` validated at construction (canonical lowercase
  ids, exact types, no duplicate condition, no empty condition, conditions in attribute-id order; `DocumentFilter.of` sorts),
  `is_empty`, `restricted_to`, `check_condition_values` (each value canonical for **its attribute's type**; unknown attribute =
  `REFERENCE_NOT_FOUND`) and the pure predicate `matches`.
- `storage/repo.py` (read-only additions, no write method, no schema, index or migration change):
  `list_attribute_values(q, attribute_ids, *, chunk=None)` (chunked `IN` lists, merged and ordered by attribute id then document id,
  rows validated while loading) and `list_attribute_value_counts(q)` (`GROUP BY attribute_id, value_type, value`, validated:
  a damaged row is an `IntegrityError` with ids only). Group memberships reuse `list_group_memberships`.
- `app/document_filters.py`: `document_filter_options(session)` and `filter_documents(session, criteria)`, each in **one**
  `store.read()` transaction, immutable results (`DocumentFilterOptions`, `FilteredDocuments`); empty filter = every document in the
  ordinary list order; each id once; unknown ids, invalid values and damaged rows fail closed with ids and reason tokens, never
  values or names; helpers `include_selected` and `ambiguous_values` (labels only).
- Tests: `tests/unit/test_document_filter.py` (64), `tests/storage/test_repo_document_filters.py` (12),
  `tests/app/test_app_document_filters.py` (38).

## 4. Independent SQL-oracle evidence

The oracle is plain read-only `sqlite3` with one `EXISTS` (groups) and one `EXISTS ... OR NOT EXISTS` clause per condition,
written in `tests/app/test_app_document_filters.py::oracle_ids`; it never calls the production predicate.

| Check | Result |
|---|---|
| Seeded combinations, 40 documents, 6 groups, 4 attribute kinds, Unicode-distinct values | **350** random filters equal the oracle (id for id, in order, no duplicates; more than 100 non-empty and more than 5 empty results) |
| Pure predicate against a second hand-written evaluation | all **65,536** states of a small universe (8 group sets x 64 condition sets x 8 memberships x 16 stored states) plus a hypothesis property |
| Large project, 300 documents, 40 groups of 60, 21 attributes (large group) | **150** seeded filters equal the oracle; options' group counts, value counts and missing counts equal SQL `count(*)` |
| Chunk sizes 1, 2, 3 and 400 | identical results (`test_the_chunk_size_never_changes_a_result`, storage chunk-boundary tests) |
| No N+1 | the number of repository statements is equal on 6 and on 60 documents |
| Read-only | one `store.read()` per query, no write transaction opened; every table and the project file digest are unchanged after queries; `check_full` is clean and complete |

## 5. Zero-count value preservation

A selected canonical value that no document stores any more is **never dropped**: `filter_documents` accepts it (matches
nothing, no error), `include_selected` adds it with count 0, the dialog shows it checked with a tooltip, and unchecking it works.
Window path: `test_the_value_of_a_selected_choice_that_nobody_holds_any_more_stays_selected_and_can_be_unchecked`; dialog:
`test_a_selected_value_nobody_holds_is_listed_with_count_zero_and_can_be_unchecked`; native: screenshot `18-dialog-zero-count-value`
(value "10" listed as "10 (0)" after its only holder was cleared through the window's own request).

## 6. Qt filter controls and Spanish wording

One **Filtros** tool button (menu: **Filtrar documentos…**, **Quitar filtros**; the same two actions in the document list's context
menu) and a fixed-height, elided summary in the **Documentos** heading row (no second tool bar, no button row). Summary texts:
`Sin filtros (N)`, `Filtro: M de N`, `Filtro: 0 de N`, `Filtro: actualizando…`, `Filtro: error`, `Sin documentos`; the tooltip and
accessible name hold the whole sentence and name the selected groups and values. The dialog has the explanation of OR and AND,
checkable groups with member counts, attribute sections with stored values and counts, **Sin valor** with its count, **Aplicar**,
**Cancelar**, **Quitar todos**. The filter dialog is behind the existing `Prompts` abstraction (`choose_document_filter`).

## 7. Excluded-document navigation

The list is always complete (rows are hidden, never removed): the group-member editor offers all documents
(`test_group_and_attribute_editors_still_see_every_project_document`), `_navigate`, "Abrir documento del grupo" and the coded-quotation
jump reach hidden documents, which then show marked and uncounted. **Found by testing:** Qt's keyboard moves Home, End, Page Up and
Page Down (and type-ahead) selected hidden rows, which opens them; `ui/document_list.py` resolves them to visible rows
(`test_keyboard_navigation_never_selects_a_hidden_row`).

## 8. Latest-request-wins and lifecycle

Two sequences (filter options, filtered results), each advanced by every request and every clearing; a reply is applied only if its
sequence is the newest, its generation is current, the project is open and (results) its criteria equal the active ones. Obsolete
replies are logged as discarded; obsolete **errors** are now discardable too (`on_error` may return `False`). A metadata change
(group, membership, attribute, value or document) refreshes an active filter once (options first, which removes conditions of deleted
groups or attributes; then the results) and costs nothing while no filter is active.

| Scenario | Test |
|---|---|
| A to B to A, replies newest first | `test_a_then_b_then_a_with_replies_in_the_worst_order_never_shows_b` |
| Same criteria twice (repeated refresh) | `test_the_same_criteria_requested_twice_applies_only_the_newest_reply` |
| Old error after newer success; old success after newer failure | `test_an_old_error_arriving_after_a_newer_success_changes_nothing`, `test_an_old_success_arriving_after_a_newer_failure_changes_nothing` |
| Options overtaken by a refresh keeps the requested dialog | `test_options_replies_follow_the_same_rule_and_a_wanted_dialog_survives_a_refresh` |
| One refresh, no loop | `test_changes_that_affect_the_filter_refresh_it_once_not_in_a_loop`, `test_changes_with_no_active_filter_cost_no_filter_requests` |
| Project closed with replies on the way; reopened | `test_a_reply_for_a_closed_project_never_touches_a_reopened_one`, `test_closing_the_project_clears_the_filter...` |
| Window closed with requests pending, lock released | `test_closing_the_window_with_filter_requests_pending_releases_the_project_lock` |
| States: none, pending, ready, zero matches, project without documents, failed | `test_apply_and_clear...`, `test_a_pending_filter_says_it_is_updating...`, `test_zero_matches...`, `test_a_project_with_no_documents...`, `test_a_failed_filter_never_shows_an_unfiltered_list...` |

**Found by testing:** after a failed filter, choosing the same criteria again did nothing (equal criteria); a failed filter is now
retried.

## 9. Geometry and viewport

`tests/ui/test_ui_a76_geometry.py` (offscreen; windows created at the target size, actual sizes read back):

- the heading row adds no minimum width: with and without it, the window, central widget, both splitters and the navigator have equal
  minimum **width** hints at 1024 x 576, 1100 x 520 and 1280 x 720, and a 600-character summary or detail text changes no hint and no
  size;
- applying, changing and clearing a filter never changes the window width or the text viewport width, and a late quotation (0.5 and
  0.999) of a document the filter excludes is visible with its exact UTF-16 position (3 sizes x 2 positions);
- resize-after-open sequence with and without an active filter gives **identical** widths at every step.

Measured minimum hints, baseline against this change (`min-size-hints-*.json`):

| Platform | Window | Central | Outer / inner splitter | Navigator width | Navigator height | Right column height |
|---|---|---|---|---|---|---|
| offscreen | 920 x 571 = baseline | 920 x 517 = baseline | = baseline | 258 = baseline | 321 (baseline 314, **+7**) | 337 |
| native Windows | 473 x 571 = baseline | 473 x 519 = baseline | = baseline | 153 = baseline | 303 (baseline 299, **+4**) | 329 |

The navigator's own minimum **height** hint grows by the heading row (the button is taller than the old plain label: +7 px offscreen,
+4 px native). It stays below the right column's minimum (337 and 329), so the window, central and splitter minimums do not move
(asserted: `navigator height <= right column height`). Nothing is claimed beyond that.

**G1 (pre-existing, not fixed, not claimed fixed).** A7.5 geometry finding 1: a window shrunk after the project opened grows again at
the next navigation. In this run's sequence (create at 1280 x 720, open, shrink to 1100 x 520, navigate to 0.999) the width went
1100 -> 1278 **identically with and without an active filter**; the filter neither causes nor changes it. It remains a candidate for
its own corrective increment.

## 10. Large-document navigation (large group, synthetic)

`tests/ui/test_ui_a76_large.py` (7 tests; a private copy of the pinned large project plus 297 small documents, 40 groups of 60, 21
attributes; windows created at 1100 x 520 and 1280 x 720): with a filter that **excludes** the 1.9 M code point document, navigation to
its quotations at **0.75 and 0.999** lands on the exact UTF-16 position, inside the viewport and painted with the emphasis colour (the
Stage 6a checks), the row shows "— Fuera del filtro", the summary counts 298 of 300 and the window and viewport widths do not change;
applying and clearing a filter while the document is displayed leaves its 5,000 highlight ranges, the emphasized quotation, the cursor
and the scroll position byte-for-byte equal. Measurements (no thresholds): `document_filter_options` 21.4 ms; `filter_documents` on 300
documents, median 47.1 ms, max 86.4 ms (150 runs); a filter applied and shown in the window in 74 to 78 ms.

## 11. Native Windows smoke

`tools/gui_smoke_a76.py` (native `windows` Qt platform, real window, worker and dialog; a timer owned by the script checks boxes and
presses buttons): **33 of 33 checks** (`gui-smoke-a76.json`), 19 screenshots in `screenshots/` (all inspected). Covered: unfiltered
state, the menu, the dialog (groups with counts, every attribute's values with counts and **Sin valor**, a long group name and a long
attribute name, NFC and NFD "Educación", a no-break space and a trailing space, a 28-digit decimal with a decimal comma, dates,
Sí/No), a group filter, an attribute filter with **Sin valor** and look-alike values, the open document outside the filter, an empty
result, a selected value that vanished, a narrow window, cleared; every result compared with an independent SQL oracle; widths
recorded at every step (1280 x 720 actual, viewport 688, constant; the narrow window was requested at 900 x 560 and is 900 x 572, the
height clamped to the window minimum).

Found while inspecting, and fixed in this stage: (1) the code-point annotation of look-alike texts listed only the first eight code
points, so NFC and NFD "Educación" had the same label; it now lists the special code points with their position and the length
(`U+0301@9; 10 car.` against `U+00F3@8; 9 car.`); (2) the summary "Filtro activo: 3 de 6 documentos" was cut to "Filtro activo: 3 de …"
in the narrow navigator column; the visible text is now short ("Filtro: 3 de 6") and the whole sentence is the tooltip.

Display clamping and limits: the summary and long names are elided with an ellipsis (tooltips hold the whole text); the dialog's long
section titles and group names are elided at its right edge; the navigator's list shows two or three rows at 1280 x 720 (all content
reachable by scrolling; pre-existing layout); the **Códigos** toolbar overflow of A7.5 is unchanged. No unexplained width change was
observed in this run. **No accessibility certification is claimed**: the smoke test is scripted, so keyboard order, input methods,
high-contrast themes and screen readers are not exercised beyond the offscreen key-event tests (Space toggles, arrows, Tab to the
buttons, no hidden-row selection).

## 12. Scope and boundary review

No schema, index, migration, setting, backup-policy, ADR or MVP-scope change; no new dependency; `app/retrieval.py` and the highlighting
code are untouched; no write method added; no document deletion; no real researcher files (synthetic data only, under `tmp_path` and
scratch folders outside the repository); no push, merge or rebase. Files and source encoding: all new source is ASCII with `\u` escapes
(the repository convention), LF line endings.

## 13. Known limitations

- Look-alike detection is a label, not a guarantee: NFKC-equivalence, control and format characters, white space and a shared
  displayed text are flagged; not every visually identical sequence is.
- Counts in the dialog are over the whole project, not narrowed by the other selections.
- A very large number of distinct text values makes a long list (all are listed; there is no search box).
- The summary is short on purpose; the whole sentence needs the tooltip or the accessible name.
- Not implemented by design (D9): ungrouped documents, ranges, negation, saved filters, filters on coded-quotation retrieval.
- G1 (section 9) and the A7.5 **Códigos** toolbar overflow are unchanged.
- The baseline run had one process-handle-count flake in an unrelated storage test (section 1).

## 14. Remaining requirements (not A7.6)

- **A9**: retrieval of coded quotations filtered by document, document group or attribute, with the same independent-oracle standard
  (MVP section 4.2); quotations in context.
- **A11**: comparative retrieval per group or attribute value; comparison tables.
- Separately scheduled blockers named by A7.5: delete-document command with its cleanup, backup restore and crash-recovery UI, a
  corrective increment for G1.

## 15. Final gate

`.venv\Scripts\python.exe -I tools\check.py` on the tree that was committed (evidence files excluded: the gate reads nothing under
`docs/` except `docs/research-baseline`):

| Step | Result |
|---|---|
| source scan, research baseline, ruff format, ruff check, mypy (strict, 162 files) | PASS |
| import-linter | PASS, **8 contracts kept** |
| pytest (normal) | **2149 passed, 2 skipped** (the two documented symbolic-link skips), 61 deselected (baseline 1980 passed: **+169**) |
| pytest large | **61 passed** (baseline 54: **+7**) |

Two earlier full runs of this stage failed and were rerun, and are reported here:

1. The first gate run of the stage (before any change, section 1): one failure of `test_refused_openings_leak_no_handles`.
2. The first gate run after the implementation: (a) `source scan`: a literal U+2026 in `ui/messages.py` (my code; fixed: written as an
   escape) and (b) `test_repeated_sessions_leak_no_handles` (`226 <= 224` handles), the same handle-count family as item 1, in the same
   unrelated storage test file. That file passes alone (three of three runs after the fix) and the final full run passed. Two of
   four full runs of this repository state therefore showed one such timing-sensitive handle-count failure, one of them on the
   untouched baseline; nothing in A7.6 touches opening, locking or closing a project. It remains an existing weak test, not fixed here.

New tests of this stage: unit 64, storage 12, application 38, window 32, dialog 10, geometry 13 (normal group, 169 in all including the
shared-fixture cases); large 7.
