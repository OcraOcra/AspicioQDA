# A9.2d closeout: native Windows acceptance of the retrieval filter

Status: **A9.2 is complete; A9 as a whole is NOT complete.** Branch `m1/a9`, on `4a99bdfbfa758a5c1e26cea1142edcc8cc22ff69` (A9.2c2);
written 2026-11-10. Scope is A9.2d only: native-platform acceptance, geometry measurements, failure and state checks, integrity
checks, and the implementation-status text of two documents. **No production code, schema, migration, dependency, ADR, MVP-scope,
golden or existing-test change.** Synthetic data only. Nothing pushed, merged or rebased.

## 1. Verified baseline
| Check | Result |
|---|---|
| `git rev-parse --abbrev-ref HEAD`, `git rev-parse HEAD`, `git status --porcelain` | `m1/a9`, `4a99bdfbfa758a5c1e26cea1142edcc8cc22ff69`, empty |
| `.venv\Scripts\python.exe -I tools\check.py` on the untouched tree, run to completion **before any repository file was created or edited** | exit 0, 8 of 8 PASS: pytest **2483 passed, 2 skipped, 72 deselected**; large **72 passed**; import-linter **8 contracts kept, 0 broken**; mypy clean (176 source files); ruff format and check clean; source scan and research baseline pass |
| Environment | Windows 11 (10.0.26300), Python 3.15.2, PySide6 6.12.0 (Qt 6.12.0); the smoke and the geometry tool ran on the Qt platform `windows` (they refuse any other, the geometry tool accepts `offscreen` only with `--allow-offscreen`, for a comparison) |

The baseline equals the reported A9.2c2 gate. No Windows handle-count failure occurred in the baseline or in the final gate run.

## 2. A9.2 commit history
| Stage | Commit | Subject |
|---|---|---|
| A9.2a | `4a1098a` | options query and worker requests (`LoadRetrievalFilterOptions`, `LoadFilteredCodeRetrieval`) |
| A9.2b | `e1ae8f9` | standalone `RetrievalFilterDialog` |
| A9.2c1 | `218dcf8` | integration in the coded-quotations panel; strict latest-wins freshness |
| A9.2c2 | `4a99bdf` | the filter follows metadata changes; explicit pruning and notices |
| A9.2d | this commit (its hash is in the final report; a document cannot contain its own commit hash) | native acceptance, geometry, closeout |

Evidence of the earlier steps: `docs/evidence/a9-2a/A92A_EVIDENCE.md`, `a9-2b/A92B_EVIDENCE.md`, `a9-2c1/A92C1_EVIDENCE.md`, `a9-2c2/A92C2_EVIDENCE.md`;
of A9.1: `docs/evidence/a9-1a` to `a9-1d` (closeout `a9-1d/A91D_CLOSEOUT.md`).

## 3. Changed files
| File | Change |
|---|---|
| `tools/gui_smoke_a92d.py` | new: native Windows acceptance of the whole workflow (real `MainWindow`, worker and dialogs; independent SQL oracle; 225 checks) |
| `tools/gui_geometry_a92d.py` | new: native geometry measurements of the workflow against two controls, with the banner shown and cleared |
| `tests/ui/test_ui_a92d_reference_policy.py` | new: 4 tests that pin the missing-reference policy of section 8 (imports the A9.2c1 helpers; defines its own fixtures) |
| `docs/architecture/ARCHITECTURE.md` | implementation status: the A9.1 sentence that said nothing in the window reaches the filtered retrieval was out of date; new A9.2 entry |
| `docs/product/UX_WORKFLOWS.md` | the Stage 6b sentence about retrieval by document, group or attribute; new paragraph for the implemented filter, separating it from the requirements still to come. No requirement removed or weakened |
| `docs/evidence/a9-2d/A92D_CLOSEOUT.md` | this file |

`src/`, `tests/ui/conftest.py`, every existing test and golden are untouched (`git status --porcelain` shows only the files above).

## 4. Requirement-to-test traceability
"Smoke" is a scenario of `tools/gui_smoke_a92d.py` (section 5); the unit rows are existing tests that are unchanged.

| Requirement | Existing tests | Native smoke |
|---|---|---|
| The panel offers the filter in its own menu; clearing needs an active filter; no filter = the Stage 6b panel | `test_ui_a92c1_retrieval_filter.py`: `test_the_panel_offers_two_actions...`, `test_the_actions_need_an_open_project...`, `test_the_unfiltered_panel_text_and_requests_are_exactly_those_of_stage_6b` | 1 |
| Documents, groups and typed attribute conditions with the documented AND/OR rules; exact values; `Sin valor`; look-alike labels | `test_ui_a92b_retrieval_filter_dialog.py` (28 tests); `test_app_retrieval_filters.py` (420 seeded combinations against the SQL oracle) and `test_app_retrieval_filters_large.py` | 3 (documents, then groups and typed conditions added in the real dialog; compared with the oracle; each part alone gives strictly more) |
| Results keep code and subcode semantics; counts come from the result DTO | `test_the_filtered_counts_are_the_results_own...`, A9.1c/d oracle tests | 1, 3 (every count line equals the oracle's numbers formatted by `messages`) |
| A valid zero result is not an error | `test_a_valid_filter_without_results_is_an_empty_state...` | 4, 5 |
| A selected value nobody holds stays selected, count 0, zero results | `test_a_selected_value_nobody_holds_is_listed_with_count_zero...` (dialog), `test_a_selected_value_nobody_holds_any_more_stays_selected...` (window) | 5 (two real value edits; the real dialog offers `10 (0)`, checked) |
| Opening and cancelling the dialog changes nothing | `test_cancelling_changes_neither_the_criteria_nor_the_panel...` | 2 |
| Clear restores the original unfiltered retrieval; reapply | `test_clearing_restores_the_unfiltered_panel_exactly` | 6 (ids, rows and counts equal the first unfiltered ones) |
| Metadata changes synchronize the filter (membership, values, group and attribute edits) | `test_ui_a92c2_retrieval_sync.py` (44 tests) | 7 (membership out and back, a value cleared, set, and one that makes another document pass) |
| Renames keep the stable selection | `test_renaming_keeps_the_stable_selection...` | 8 (group and attribute; the real dialog shows the new names, checked) |
| Deleted references are reconciled explicitly, with a message, from successful options | `test_deleting_a_referenced_group...`, `..._attribute...`, `test_when_every_criterion_is_removed...` | 9, 12 |
| A failed filtered retrieval clears the list and never falls back to unfiltered | `test_a_failed_filtered_retrieval_clears_the_list...` | 12, 14 |
| A failed options read prunes nothing; the next good read reconciles first | `test_a_failed_refresh_is_no_proof_of_deletion...` | 12 |
| Strict latest-request-wins; stale successes and errors discarded | A9.2c1: ten held-reply scenarios (its section 6); A9.2c2: its section 6 | 11 (see section 6) |
| Closing a project invalidates what is on its way | `test_closing_the_project_with_a_filtered_reply_pending...`, `..._refresh_pending...` | 12, 13 |
| The filter is independent of the navigator; navigation reaches a document the navigator hides | `test_the_retrieval_filter_and_the_navigator_filter_never_touch_each_other`, `test_the_navigator_filter_and_the_retrieval_filter_are_synchronized_independently`, `test_navigation_to_a_document_the_navigator_excludes...` | 10 |
| Session only; reset by close and open | `test_closing_the_project_resets_the_criteria...`, `test_the_criteria_are_never_stored` | 13 |
| Filtering writes nothing | `test_a92a_worker`: `test_the_requests_leave_the_project_file_identical`; `test_the_synchronization_itself_only_reads...` | 2 to 6 (table digests), 15 |
| Geometry of the heading, the summary and the synchronization | `test_the_retrieval_heading_adds_no_minimum_or_preferred_width...`, `test_applying_changing_and_clearing...`, `test_synchronizing_the_filter_never_changes_the_geometry` (offscreen) | the geometry tool (section 7) |
| A reference that no longer exists, met by the filtered retrieval itself: fail closed, no pruning, no options refresh; the dialog lists it | **new:** `test_ui_a92d_reference_policy.py` (4 tests) | 14 |

## 5. Native Windows smoke
Command: `.venv\Scripts\python.exe -I tools\gui_smoke_a92d.py --scratch <new folder outside the repository> --shots <folder>`.
Result on the final tree: **exit 0, 225 of 225 checks passed**, platform `windows`, about 13 s.

**What is real and what is scripted.** Real: `MainWindow`, its worker thread, the Qt platform, the **real `RetrievalFilterDialog`** (opened modally by the window and driven by a
timer set up by the script, which checks boxes and presses **Aplicar**, **Cancelar**, as a person would) and the **real `DocumentFilterDialog`** for the navigator. Scripted answers: the group form,
the member chooser, the attribute form, the value editor and the confirmations (their own native smoke tests are A7.3 and A7.4's). Run-time seams in the script, never edits of production code:
the worker functions `retrieve_filtered` and `retrieval_filter_options` are replaced for the failure checks, and `Held` collects worker replies to deliver them in any order. The expectations
come from an **independent read-only SQL oracle** (recursive CTE, `IN`, `EXISTS`, `NOT EXISTS`, `ORDER BY`) written for this script; it calls no production filtering function.

**World.** Six documents (names with accents, an em dash and an astral character in the text), codes Educación > Acceso, Calidad > Docentes and Salud, 18 quotations (one uncoded) with up to 2 codings each,
groups Norte, Sur, Vacío (empty) and Oeste, attributes Sector (text; *Salud* and the NFC and NFD spellings of *Educación*, which stay separate choices), Activo (boolean) and Cifra (number).

| Scenario | Checks | Exercised |
|---|---|---|
| 1 open, parent code, subcodes | 6 | project opened through the action; parent code selected; *Incluir subcódigos* on; unfiltered ids and counts equal the oracle; summary empty; menu has the two actions |
| 2 real dialog, cancel | 6 | dialog lists documents, groups and attributes; nothing checked; cancel leaves criteria and panel identical; only the options were requested |
| 3 combined criteria | 18 | 4 documents; reopen shows them checked; then groups (2), Sector (2 values) and Activo (true) added; oracle equality at each step; the combination is strictly smaller than the documents, the groups and the typed conditions alone; summary *4 documentos, 2 grupos, 2 atributos* |
| 4 zero result | 8 | the empty group: no quotations, *Ninguna cita cumple el filtro.*, state ready, no error banner; scenarios 2 to 4 wrote nothing (all table digests equal) |
| 5 count-zero value | 16 | `Cifra = 10` (two documents) then both values cleared through the real value editor: the selection stays, zero results, no removal announced, the real dialog offers `10 (0)` checked |
| 6 clear and reapply | 10 | clear gives the original unfiltered ids, rows and counts, summary empty, clear disabled; reapply equals the oracle and the first results; the project is unchanged by filtering |
| 7 membership and values | 32 | a member leaves a group; a value is cleared, set; another document is made to pass; everything restored; each step equals the oracle, the criteria never change |
| 8 renames | 10 | group and attribute renamed: criteria identical, results unchanged, no removal notice; the real dialog shows the new names, checked |
| 9 deletions | 21 | the group is deleted: only it leaves the criteria, the banner names it and says the list was updated, summary follows; the attribute likewise; oracle equality; what is left is as expected |
| 10 navigator and navigation | 13 | a navigator filter (real dialog) hides document 1 while the retrieval holds it; criteria and results untouched; the first quotation of the hidden document is reached and selected in its own document, marked *— Fuera del filtro*; its stored range unchanged; clearing the navigator filter leaves the retrieval alone |
| 11 pending and stale | 24 | three dialog applications with replies held (A, B, A again): while pending the panel is empty and the summary says *actualizando…*; replies delivered newest first, then the oldest (same criteria), then the middle one: nothing changes, both logged `discarded`; a stale error after a newer success changes nothing; two successful renames with their option reads held: the older options reply asks for nothing and is discarded, the newest asks exactly once |
| 12 failures | 21 | a failed filtered retrieval clears list and counts, shows *error*, asks for no unfiltered retrieval; recovers on the next request; a failed options read after a real group deletion prunes nothing and asks for nothing, the banner says the refresh did not happen; the next good read removes the group by name; a reply that arrives after the project closed changes nothing |
| 13 close and reopen | 4 | criteria and summary cleared by closing; after reopening the filter is empty and the unfiltered retrieval equals the oracle |
| 14 missing reference | 21 | on a scratch copy a group is removed from the stored project behind the window's back: the filtered retrieval fails closed (no quotations, *error*, no unfiltered fallback), the criteria are not pruned, no options refresh was asked; the real dialog lists the group under **Ya no existen**, checked, and returns it unchanged; cancelling changes nothing; unchecking it and applying repairs the filter; clearing restores the unfiltered retrieval |
| 15 shutdown and integrity | 3 + 12 | no script failure inside a dialog step; the worker finished; both project locks free; the tables `quotation`, `coding`, `code`, `document`, `source_revision` of both files have exactly the digests of the freshly built project; `check_full` clean and complete on both files |

The script prints a JSON object (scenarios, check names, geometry, texts) and exits non-zero on any failed check.

## 6. Seeded-defect checks (run-time, production untouched)
The script can inject a defect at run time (`--seeded-defect`), and the same checks must then fail.
| Defect | Result | Failing checks |
|---|---|---|
| `stale-guard`: `MainWindow._retrieval_is_current` ignores the request sequence (the code, toggle and criteria safeguards remain) | exit 1, 212 of 213 | "both stale replies are logged as discarded": the older reply **for the very same criteria** is applied (the middle one, for other criteria, is still stopped by the criteria safeguard, which is why the scenario repeats the criteria A, B, A) |
| `options-guard`: `MainWindow._retrieval_options_current` always true | exit 1, 211 of 213 | "the older options reply asks for nothing" (a retrieval is asked for) and "... is logged as discarded" |

A third, in the pytest suite: with `MainWindow._filtered_failed` changed at run time to ask for the options after a failure, `test_a_missing_reference_met_by_the_filtered_retrieval_fails_closed...` fails.
(The integrity checks are skipped in seeded runs, hence 213 checks.)

## 7. Screenshots inspected
Taken by the smoke (`--shots`) on the native platform at 1280 x 720; kept outside the repository (they hold only synthetic data; the command above regenerates them).
Inspected: `05-dialog-combined` (documents, groups and typed values checked, explanation text readable, buttons visible), `06-combined-filter-active` (summary and counts of the active filter),
`17-after-group-deleted` (banner: group deletion and *Se quitó del filtro de citas el grupo «Sur Central»*), `31-ghost-fail-closed` (error banner; list and counts empty; no unfiltered quotations),
`32-dialog-ya-no-existen` (the missing group listed first, checked, under **Ya no existen**).
What they show that the numbers do not: **at the default width of the right column (274 px, the same at 1024, 1100 and 1280) the heading and the summary are cut**: *Citas codificad…* and *Filtro activo: 4 …*
(*Filtro activo: er…* when failed). The full sentence is the tooltip and the accessible name, and the banner and the counts carry the state, so nothing is lost for assistive technology, but a sighted person cannot read the
active criteria without hovering. A9.2c1's remark that the title "fits at the real font" does not hold on this platform (section 12). The counts line wraps to 4 lines at 1280 x 720.

## 8. Missing references: current behaviour (kept as is)
| Situation | Behaviour (all observed natively, scenarios 9, 12, 14) |
|---|---|
| a group, attribute or value is **changed or deleted through the window** while a filter is active | invalidate at once; options re-read; criteria reconciled with `restricted_to` from **successful** options only; the removal is announced in the banner with the names the window last saw; one retrieval for the accepted criteria |
| the options read after such a change **fails** | nothing is pruned (a failed read is no evidence), nothing is asked, the filter shows *error*, the list stays empty; the next successful options read reconciles first |
| the filtered retrieval itself meets a reference that **no longer exists** (not through a change handled by the window: here removed from the stored project behind it) | **fails closed**: list and counts cleared, *error*, banner ends *no se muestran citas sin filtrar*; the criteria are **not** pruned; **no options refresh is requested** by the error handler |
| the person then opens the filter | the real dialog lists the missing reference under **Ya no existen**, checked; unchecking and applying, or **Quitar filtros de citas**, recovers |

**Difference from A7.6, documented, not changed.** The navigator's results handler asks for its options on `REFERENCE_NOT_FOUND` so the missing reference is removed at once; the retrieval filter does not.
`test_ui_a92d_reference_policy.py` pins both sides (the retrieval asks for the options only once, for the dialog; the navigator twice). Whether the retrieval should refresh automatically is a **future design
decision**, not a defect found here: with A9.2c2 in place the situation arises only for changes made outside the window's own handlers (for example another tool or a hand edit of the project).

## 9. Geometry (native Windows, `tools/gui_geometry_a92d.py`)
Three arms in fresh windows on fresh copies of one project, three repeats each, at 1024 x 576, 1100 x 520, 1280 x 720 and the default size (all 36 runs; results identical in all three repeats: **0 changes classified C**):
`control` (no retrieval filter), `filtered` (a group and Sector condition, followed through rename, membership change, value change and group deletion, then cleared) and `same-banner` (no filter, but the
banner is given the exact text the filtered arm showed, so a longer message cannot be mistaken for the filter). Every step is measured **with the banner visible** and again **after clearing it**.

**Measured (control vs filtered; "after" = after the group deletion step, banner visible):**
| | 1024 x 576 | 1100 x 520 | 1280 x 720 |
|---|---|---|---|
| window, requested to actual | 1024 x 576 | 1100 x **572** (minimum height, 520 asked) then 573 | 1280 x 720 |
| window width before / after, control and filtered | 1024 / 1024 | 1100 / 1100 | 1280 / 1280 |
| window height before / after, control and filtered | 576 / 576 | 572 / 573 | 720 / 720 |
| window minimum hint, control and filtered | 473 x 572 → 473 x 573 | same | same |
| window preferred size, control | 1798 x 1120 → 1121 | same | same |
| window preferred size, filtered | 1798 x 1156 (filter on) → 1175 (long banner) → 1121 (cleared) | same | same |
| splitters outer / inner, control | 330, 114 / 274, 448, 274 | 330, 110 / 274, 524, 274 | 408, 180 / 274, 704, 274 |
| splitters, filtered, banner of 221 characters | outer 315, 110 | outer 312, 110 | outer 407, 180 |
| text viewport width, all arms | 432 | 508 | 688 |
| counts label height, control / filtered | 36 / 48 | 36 / 48 | 36 / 72 |
| quotation list height, control / filtered | 52 / 48 | 52 / 48 | 78 / 66 |
| filter dialog: minimum hint, initial size | 382 x 360, 540 x 560 | same | same |

The window's own width never changed in any run (the width spy counted 0 resizes in all 36); no run changed the text viewport width or the window's minimum width hint.

**Classification** (a change of a metric at a step, relative to the step before; 122 changes in all, 52 A and 70 B counted over the four sizes and both measurement points; 0 C):
* **A, existing behaviour reproduced by the control (no retrieval filter at all):**
  * a group rename raises the window's minimum height hint (572 → 573), the preferred height (+1) and, at 1100 x 520, the window height (572 → 573) by 1 px (offscreen it was 2 px);
  * a longer banner message lines (banner height 18 → 36, preferred height +18) and takes the room from the outer splitter (330 → 315/312) in the `same-banner` arm exactly as in the `filtered` arm. This is a pure banner effect: the text is what the filtered arm showed, with the filter absent.
* **The A9.2c2 observation (the window growing from about 1434 to 1518 px with any banner text) is not reproduced natively** (native window width: constant; native minimum width hint 473, offscreen 920). It reproduces **offscreen**: the same tool with `--allow-offscreen` gives 1434 → 1518 → 1530 px in the control arm and, identically, in the filtered arm. It is therefore existing behaviour of the offscreen platform, not caused by A9.
* **B, additional change caused by the retrieval filter (identical in every repeat), all vertical and all in the right column's content:** while a filter is active the counts line is longer and wraps to more lines (+12 px at 1024 and 1100, +36 px at 1280), the quotation list under it is 4 to 12 px shorter, and the right column's and the window's *preferred* height grow by 36 px; all return to the control's values when the filter is cleared. **No other metric changed**: not the window's size, its minimum hints, its preferred width, the splitters, the text viewport, the navigator, or the list's width. A9.2c1 had recorded that the longer counts line wraps; what was not measured before is the effect on the preferred height and the list.
* **C, not confidently attributable:** none. (A single mismatch between arms is always reproduced in the arm's own repeats.)

**Assessment.** The retrieval filter introduces **no change to the window's width, height, minimum hints, splitters or text viewport**, and the banner effects reproduce without a filter, so no A9 geometry regression of the kind the existing tests guard was found
and **no failing test was preserved and no production fix was attempted**. The B change is real and small; whether 4 to 12 px of the list (which is already only 52 px high at 1024 x 576 and 78 px at 1280 x 720, before any filter) is acceptable is a UX call recorded as an open item (section 12),
and the tool reproduces it on demand. The pre-existing G1 behaviour was not touched. (The existing geometry tests clear the banner before measuring; this tool measures both.)

## 10. Golden, oracle and integrity compatibility
* **Goldens and oracle.** The A9.1a goldens, the A9.1c oracle campaign (420 seeded combinations), the A9.1d large-project oracle (230 seeded combinations, 85 batch-boundary runs) and every Stage 6b and A9.2 test pass unchanged in the final gate (section 11). The native smoke uses its own oracle written for this script and agrees with the window in all 23 comparisons (21 filtered states, each checking ids, order, every count, the document scope and the state, and 2 unfiltered ones).
* **No project-data writes by filtering.** Scenarios 2 to 4 (cancel, documents, groups, typed conditions, zero result) leave **every table of the project** with the digest it had before; scenario 6 (clear and reapply) leaves every table with the digest it had after the value edits of scenario 5. The only writes in the whole run are the metadata changes made on purpose (membership, values, renames, two deletions).
* **Stored research data.** After the whole run, in the main project and in the scratch copy used for the removed reference, the tables `quotation` (start, end, snapshot, revision), `coding`, `code`, `document` and `source_revision` have exactly the digests of the freshly built project. `check_full` reports both files clean and complete.
* **Unicode.** The world has an astral character (two UTF-16 units, one code point) in every document, accented names, an em dash, and NFC and NFD spellings of one attribute value that stay separate choices; no stored text is changed; quotation ranges are untouched.

## 11. Final quality gate
Final gate (`.venv\Scripts\python.exe -I tools\check.py`, run on the final test and tool tree; the only change after it is this section's wording): exit 0, 8 of 8 PASS.

| Check | Result |
|---|---|
| source scan, research baseline | PASS |
| ruff format, ruff check | PASS |
| mypy (strict) | PASS, 179 source files |
| import-linter | PASS, 8 contracts kept, 0 broken |
| pytest | **2487 passed, 2 skipped** (2483 + 4 new), same 2 environmental skips |
| pytest large | **72 passed** |

## 12. Known limitations and unresolved issues
1. **Heading and summary are cut at the default column width** (section 7). Functionally complete; the active criteria are readable only by tooltip. A design decision for the UX owner (for example the summary on its own line, or a wider default column), not made here (the summary policy says counts are acceptable and no redesign was allowed).
2. **The filtered counts line wraps to 2 to 4 lines** and the quotation list is already small (section 9, class B). Same decision as item 1.
3. **A filtered retrieval that meets a missing reference does not refresh the options** (section 8). A future design decision; pinned by a test.
4. **G1 (the A7.5 shrink-then-grow finding) and the +1 px minimum-height shift on a group rename** are pre-existing and untouched.
5. **The scripted dialogs** (group, member, attribute, value, confirmations) are not driven as real windows in this smoke; the real ones are covered by A7.3 and A7.4.
6. **A scripted smoke test is not a manual accessibility review.** Screen-reader behaviour, focus order across the two dialogs and high-contrast rendering were not examined.
7. **No document-deletion feature exists**, so the "deleted document" reference path is covered at domain and application level only (A9.1c, A9.2a), not through the window.
8. **Not implemented, not claimed:** the quotation **context preview**, **centre-area tabs** for retrieval (the UX requirement stands; the panel is the right-hand column), export of a filtered retrieval, comparative retrieval (A11), names in the filter summary, memos on quotations. **A9 as a whole is not complete.**
9. The two new tools are not part of `tools\check.py` (they need a visible desktop); they are linted, formatted and type-checked by it.
10. Process notes: two of my own scripts first wrote CRLF line endings and a tool call turned `\uXXXX` escapes into literal accented characters; both were reverted to the repository's LF and ASCII-source convention before the gate.

## 13. Prerequisites for A9.3 (context preview and the rest of A9)
1. A decision on items 1 and 2 of section 12 before more content is added to the right column: the context preview needs vertical room that the list does not have at 1024 x 576 (52 px) and 1100 x 520.
2. A decision on the centre-area tabs: the UX requirement says retrieval and search open over the centre area; A9.2 kept the Stage 6b panel. A preview inside the existing column will compete with the filter's counts line.
3. The preview should be a new **read** request (the quotation's text in its context from the stored revision, code points, never a re-anchoring), with the per-panel request sequence and the project-generation rule used here; it must not depend on the retrieval's result DTO and must not write.
4. The A9.1 contracts stay frozen: goldens, `retrieve_by_code`, the oracle and the large tests; re-run `tools\retrieval_filter_benchmark.py` if candidate loading is touched (A9.1d section 7).
5. Decide, with the user, whether `REFERENCE_NOT_FOUND` from a filtered retrieval should ask for the options (section 8) before the preview adds a second reader of the same references.
6. Keep `tools\gui_smoke_a92d.py` and `tools\gui_geometry_a92d.py` as the acceptance harness: extend the smoke with the preview's scenarios and re-run the geometry tool with the preview visible.
