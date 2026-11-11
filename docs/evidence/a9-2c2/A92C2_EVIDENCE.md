# A9.2c2 evidence: the retrieval filter follows metadata changes

Status: **implemented; final gate passed (section 9).** Branch `m1/a9`, on `218dcf8053d29f8f43a1ef0432e4fe96022358ce` (A9.2c1); written
2026-11-10. Scope is A9.2c2 only: when a *successful* change to documents, groups, memberships, attributes or values can alter what an
active retrieval filter lets through, the "Citas codificadas" panel is invalidated at once, the options are read again, the criteria are
reconciled with `RetrievalFilter.restricted_to` (explicit removal, with a message) and the retrieval is asked for once. No worker, dialog,
application, domain, storage, schema, migration, dependency, ADR or MVP-scope change; no new command; no document-deletion feature.
Synthetic data only. Nothing pushed, merged or rebased.

## 1. Verified baseline
| Check | Result |
|---|---|
| `git rev-parse HEAD`, branch, `git status --porcelain` | `218dcf8053d29f8f43a1ef0432e4fe96022358ce`, `m1/a9`, empty |
| `.venv\Scripts\python.exe -I tools\check.py` on the untouched tree (run to completion before any file was edited) | exit 0, 8 of 8 PASS: 72 large tests passed, 2441 normal tests selected (= the reported 2439 passed + 2 environmental skips; the captured tail did not show the normal pytest line), import-linter 8 contracts kept, mypy clean, ruff clean. No Windows handle-count intermittency was observed in either full run. |

## 2. Changed files
| File | Change |
|---|---|
| `src/aspicioqda/ui/main_window.py` | sync state, options lifecycle (generation-checked), reconciliation, notice, nine success-only hooks, module docstring |
| `src/aspicioqda/ui/messages.py` | two functions: removal notice, refresh-failure sentence |
| `tests/ui/test_ui_a92c2_retrieval_sync.py` | new, 44 tests (imports the A9.2c1 helpers; defines its own fixtures) |
| `docs/evidence/a9-2c2/A92C2_EVIDENCE.md` | this file |

`tests/ui/conftest.py`, every existing test, `worker.py`, `filter_dialog.py`, `app/`, `domain/`, `storage/` are untouched.

## 3. Metadata events covered
The window exposes no document deletion (group and attribute deletion keep documents), so no document-removal path exists and none was invented. The hook `_retrieval_inputs_changed()` is called only from the **success** handlers, and only when something actually changed:

| Event | Handler | Called when |
|---|---|---|
| document imported | `_document_imported` | always (the scope counts change) |
| group created | `_group_created` | always |
| group renamed or described | `_group_edited` | `value.changed` |
| group membership replaced | `_members_changed` | `value.added or value.removed` |
| group deleted | `_group_deleted` | always |
| attribute created | `_attribute_created` | always |
| attribute edited | `_attribute_edited` | `value.changed` |
| attribute deleted | `_attribute_deleted` | always |
| document attribute values saved | `_values_saved` | `value.changed` |

Not hooked, on purpose: cancelled dialogs, unchanged edits, refused confirmations and every failure handler (`_group_failed`, `_attribute_failed`, `_values_failed`). These handlers also re-read the lists (and so refresh the A7.6 navigator filter) on `REFERENCE_NOT_FOUND`; the retrieval filter deliberately does **not** follow that path, because a failed change is not a successful metadata change, and A9.2c1 specifies that an unknown reference fails closed in the panel. A test calls all three failure handlers with `REFERENCE_NOT_FOUND` and checks that no options or retrieval request is submitted. With no active retrieval filter nothing is asked (a test).

## 4. Sequence of a synchronization
1. `_begin_retrieval_sync`: `_clear_coded()` (advances `_retrieval_seq`, so any retrieval reply on its way is obsolete; list and counts cleared), state `pending` (summary "Filtro activo: actualizando…"), `_retrieval_stale` and `_retrieval_syncing` set, then `LoadRetrievalFilterOptions` under a new `_retrieval_options_seq`, recording the project generation. If the (modal) dialog is open nothing is asked until it closes.
2. While syncing, `_reload_coded` (code or toggle changes) submits **nothing**: the reconciliation asks once for the criteria that result.
3. The options reply applies only if `seq == _retrieval_options_seq` **and** it belongs to the current project generation, project open, window not closing (`_retrieval_options_current`).
4. `_reconcile_retrieval_filter`: `restricted_to(options.document_ids, filters.group_ids, filters.attribute_ids)`; if anything went, the banner says so; then `_apply_retrieval_filter(after)` (one request for the accepted state; it also clears the stale and syncing flags).
5. A failed *current* options request: criteria kept, nothing pruned, nothing asked, state `failed`, list stays cleared, banner `error`/`refusal` ending with the existing sentence "No se pudo aplicar el filtro de citas; no se muestran citas sin filtrar. Quite o corrija el filtro." The stale flag stays set, so the next successful options read (opening the dialog) reconciles first.

## 5. Reference-pruning semantics and user feedback
| Case | Result | Test |
|---|---|---|
| deleted group | removed; other conditions stay; banner `Se quitó del filtro de citas el grupo «Sur», que ya no existe. Se actualizó la lista de citas.` appended to the change's own message | `test_deleting_a_referenced_group_...` |
| deleted attribute | its conditions removed, others stay; banner names it | `test_deleting_a_referenced_attribute_...` |
| unknown documents, groups and attributes together (a filter that had failed closed) | all removed, known ones kept; plural sentence; no name is known for a ghost, so "un documento / un grupo / un atributo"; state recovers | `test_several_unknown_references_...` |
| deleted document | not applicable: no operation removes documents; `restricted_to` handles it if one ever does | (worker/domain tests of A9.1/A9.2a) |
| group or attribute renamed | the id is kept, nothing removed or announced | `test_renaming_keeps_the_stable_selection_...` ×2 |
| selected value nobody holds any more | stays selected, zero results, `Ninguna cita cumple el filtro.`, no error | `test_a_selected_value_nobody_holds_...` |
| "Sin valor" (missing) | stays a distinct condition from a value as values are cleared and set | `test_missing_stays_distinct_...` |
| every criterion removed | `...El filtro de citas quedó vacío: se muestran las citas sin filtrar.`, then exactly one unfiltered `LoadCodeRetrieval`, no filtered request, summary empty, clear action disabled | `test_when_every_criterion_is_removed_...` ×2 |

Names in the banner come from the options last read (a map kept only for the notice, reset with the project); it is a banner, never a log line.

## 6. Latest-wins and generation evidence
Replies are held on the worker side (`Held`) and delivered one at a time; the panel is compared before and after each delivery (`Trace`, `shown_state`).
| Scenario | Test |
|---|---|
| change succeeds with replies held: panel cleared and "actualizando" *before* any options arrive; toggle flips meanwhile; nothing asked until the options are delivered; exactly one `LoadCodeRetrieval` afterwards | `test_a_group_deleted_with_replies_held_...` |
| older options reply first, then newer; newer first, then older | `test_an_older_options_reply_...`, `test_a_newer_options_reply_first_...` (older one: `discarded`, panel identical, nothing asked) |
| metadata A → B → A: three changes, three options replies in three orders | `test_metadata_a_b_a_...` ×3 (only the newest asks, once; two `discarded`) |
| delayed retrieval success or error after a newer change | `test_a_delayed_retrieval_reply_...` ×2; `test_a_retrieval_asked_before_the_change_...` |
| selected code changes, toggle changes while the options are awaited | `test_selecting_another_code_or_toggling_...` (one request, for the code and toggle of now) |
| the person applies other criteria, or clears, while the options are awaited | `test_applying_a_different_filter_or_clearing_...` |
| delayed options error after newer success; delayed success after newer error | two tests; the failed state is not overwritten |
| project closed with a refresh pending (both delivery orders) | `test_closing_the_project_...` ×2 |
| reply of the previous project delivered after another project was opened (new generation) | `test_a_refresh_reply_of_the_previous_project_...` |
| no loop: one options request and one retrieval per change, still one after five event-loop turns | first test of section 5 |

**Freshness guard check.** `test_removing_the_options_freshness_guard_is_caught` runs the same scenario twice: with the guard in place the obsolete options reply asks for 0 retrievals; with `_retrieval_options_current` monkeypatched to return `True` it asks for 1, and the test fails on that. Separately, a one-off manual mutation (reverted, file compared byte for byte afterwards) removed the `_clear_coded()` call from `_begin_retrieval_sync`: 7 tests failed (the delayed-retrieval pair, invalidation-at-once, the retrieval asked before the change, and three error-state tests). Not run for every other guard.

## 7. Error handling
- Options request fails, current: see section 4 (5). With the real worker raising: the group really is deleted, the criteria **still contain it** (a failed read is no evidence), state `failed`, no retrieval of either kind was submitted; after the options can be read again, opening the dialog reconciles first, announces the group, and offers the dialog the criteria of now (empty). `test_a_failed_refresh_is_no_proof_of_deletion_...`.
- Options error obsolete: discarded, banner unchanged.
- The dialog's own failed options request (no sync pending) behaves as in A9.2c1.

## 8. Dialog, navigator independence, writes, geometry
- **Dialog.** A requested dialog survives a refresh that overtakes its options request (`_retrieval_dialog_wanted`; test with `Held`). A change that succeeds while the dialog is open asks for nothing meanwhile and changes no criteria behind it; on close, a cancel reconciles the current criteria, an accept reconciles the *accepted* criteria before they are asked: in both cases one extra options request and one retrieval for the accepted state (`test_a_change_while_the_dialog_is_open_...` ×2). A fresh options reply never applies a filter by itself.
- **Navigator.** No A7.6 state or request is read or written. Tests: deleting the group the navigator uses prunes the navigator's filter by its own refresh and leaves the retrieval criteria and results alone; deleting a group both reference prunes each independently, with each its own notice; navigator apply and clear submit no retrieval request and leave the panel identical; navigation to a document the navigator hides (marked "Fuera del filtro") works after a synchronization and leaves the panel as it was.
- **No extra writes.** Three forced synchronizations submit only `LoadRetrievalFilterOptions` and `LoadFilteredCodeRetrieval`, no member of `CHANGES`, and the project file keeps its exact bytes; after a real rename the only change request is the rename itself (`EditGroup`).
- **Geometry.** All A9.2c1 geometry tests pass unchanged. New: the same four changes (rename, memberships, a value, delete) run with no filter (control) and with an active filter give identical minimum hints at the three A7.6 window sizes. Two **pre-existing** behaviours found while measuring, neither caused by this stage (a probe with no filter at all shows both): the word-wrapped message banner widens the window with *any* text (1434 → 1518 px after a plain "Grupo actualizado."), so the longer removal notice does the same, as the navigator's removal notice already does; and a group rename changes the window's minimum height hint by 2 px. The new test therefore clears the banner before measuring and compares against the control. **Not checked:** splitter sizes between filtered and unfiltered runs (they differ by list content, e.g. 956 vs 944 px, and are covered by the A9.2c1 tests); a native Windows platform run.

## 9. Regression results and full gate
- Every existing test passes unchanged, among them the A9.1 goldens and SQL-oracle tests, A7.6 navigator tests and geometry, Stage 6b/6b.2 retrieval tests, the A9.2b dialog and the 52 A9.2c1 tests (`tests/ui` related files re-run alone: 96 passed with the new file).
- Final gate (`.venv\Scripts\python.exe -I tools\check.py`, once the last code and test change was in): exit 0, 8 of 8 PASS: pytest **2483 passed, 2 skipped** (2439 + 44 new), large **72 passed**, import-linter **8 contracts kept, 0 broken**, mypy clean (176 source files), ruff format/check clean, source scan and research baseline pass.
- Process notes: a script of mine wrote CRLF and a tool call turned `\uXXXX` escapes into literal accented characters; both were reverted to the repository's LF/ASCII convention before the gate (the diff holds only intended lines).

## 10. Remaining A9.2d acceptance requirements
1. The dialog lists references that no longer exist under *Ya no existen*, checked (A9.2b). With A9.2c2 pruning, that path is reachable only after a failed refresh or for criteria built from stale options; A9.2d should confirm the real dialog and the window agree there.
2. A `REFERENCE_NOT_FOUND` from a filtered retrieval itself (not from a successful change) still fails closed without pruning, as in A9.2c1; the person must reopen the dialog (which now reconciles) or clear. Whether it should also ask for the options automatically, like the navigator, is a decision for A9.2d.
3. The summary shows counts of criteria, not names; names are now available in the window (`_retrieval_names`) if the product wants them.
4. A native-platform geometry run and the banner's width growth with long notices (pre-existing) are not addressed here.
5. End-to-end acceptance with the real `RetrievalFilterDialog` driven through the window, and the A9 closeout evidence, remain A9.2d.
