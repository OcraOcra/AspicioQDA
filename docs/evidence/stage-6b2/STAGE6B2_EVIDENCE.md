# Stage 6b.2 evidence: strict latest-request-wins for retrieval replies

Status: **a real stale-display defect was reproduced and corrected.** Branch `m1/stage-6b`, on `63478098f0b8c9b6b0872da09e1271fa325132aa`
(Stage 6b.1); written 2026-11-08. No schema, ADR, hierarchy, highlighting or retrieval-feature change; no new dependency; the worker, the
retrieval query and the DTOs are unchanged. Synthetic data only.

## 0. Read this first
| | |
|---|---|
| **Question** | Can an obsolete retrieval reply be shown after a newer request was submitted, when its code and toggle equal the current ones? |
| **Answer** | **Yes, before this stage.** Stage 6b.1 argued the existing safeguards were sufficient and accepted that such a reply could be on screen "for a moment". That does not satisfy strict latest-request-wins, and it was reproducible with deterministic scheduling. The Stage 6b.1 statement is corrected in its evidence file. |
| **Correction** | A per-panel monotonically increasing retrieval sequence in `ui/main_window.py` (about 50 changed lines including comments). A reply, success or error, is applied only if it answers the newest request of the sequence; the code and toggle comparisons stay as additional safeguards. |
| **Result** | 8 new tests (7 functions) that check the panel after **every delivered reply**; 5 of them failed on the old code and pass now; 4 earlier tests that encoded the tolerant behaviour were rewritten to the stricter contract. Gate green (section 7). |

## 1. Request lifecycle: what identifies a reply
| Identity | Where | Used by the retrieval handlers before this stage? |
|---|---|---|
| Project generation (`_generation`, `Pending.generation`) | advanced when a create/open/close request is submitted; `_on_reply` discards a non-lifecycle reply of an earlier generation, and every reply once the window is closing | Yes, in `_on_reply` (so a project closure already discarded every earlier reply) |
| Worker request id (`SessionWorker._next_id`, `Pending` keyed by it, carried by every `Reply`) | unique per submission | Only to find the pending entry; **not** to decide whether the reply is the newest |
| Selected code id | compared at delivery (`codes.current_code_id()`) | Yes |
| Include-subcodes value | compared at delivery | Yes |
| A per-panel submission sequence | did not exist | No |

Worker execution is FIFO and replies reach the window in submission order. That guarantees an older reply is *delivered before* a newer
one, **not** that it is delivered before the newer request is *submitted*: in A -> B -> A the third request is submitted while the first
reply is still waiting in the window's event queue, and when that first reply is delivered its code and toggle equal the current ones, so the
old check accepted it. Ordered execution is therefore not sufficient for the invariant "once a newer request is submitted, an older reply must
not change the panel".

## 2. Reproduction (deterministic, no sleeps) against the code of Stage 6b.1
A `Trace` records every submission and, for every delivered retrieval reply, the panel before and after it (list ids, row texts, counts text,
banner, coded-list selection, code and toggle). The first reply is computed on the worker and left waiting in the window's event queue (the
test thread does not process events while it submits the newer requests). Failing runs on the old code (`trace.violations()` not empty):
| Test | What the old code showed |
|---|---|
| code A -> B -> A | the reply of request 1 changed the panel from empty to `Citas: 1 ... Raiz` although request 3 had been submitted |
| toggle off -> on -> off | same, for request 1 |
| a coding change, then the same code and toggle again | request 1's reply (computed before the change) was applied although request 2 had been submitted after it |
| a stale **error** (request 1 failed on a damaged hierarchy that was repaired afterwards; newer requests have the same key) | the old error cleared the list and replaced the banner by the damaged-hierarchy message |
| the window's old error and success handlers called late | the old error cleared the newer results |
Passing before and after (kept as regression tests): a hierarchy move followed by the same selection (request 1's reply equals what is already
shown, so the panel does not change), and project closure with outstanding replies, both while the request still runs on the worker and while its
reply is already waiting (the generation check discards them).

## 3. The correction
In `MainWindow`: `self._retrieval_seq`; `_reload_coded` advances it and captures the value as the request's identity (`seq`); `_clear_coded` (used by
a new selection, the toggle and failures) and `_project_closed` advance it too, so a reply to any earlier request cannot repopulate a cleared panel;
`_retrieval_is_current(code_id, include, seq)` requires `seq == self._retrieval_seq` **and** the unchanged code and toggle checks; `_coded_loaded` and
`_retrieval_failed` both take `seq`, so an obsolete success and an obsolete error are discarded the same way. The existing request-generation mechanism
(`Pending.generation`, `_on_reply`) is untouched. No timer, polling, speculative request or extra SQLite connection; worker ordering, typed errors,
busy state, navigation and shutdown are unchanged. The advance in `_project_closed` is a second safeguard: the generation check already covers closure, and
no test can tell them apart.

## 4. Results after the correction (per delivered reply)
| Sequence | Retrieval requests (log) | Applied replies | Final panel |
|---|---|---|---|
| code A -> B -> A, with a coding change submitted in between | discarded, discarded, discarded, completed (4 requests) | only the newest: `{a, g}` | the data after the change |
| toggle off -> on -> off | discarded, discarded, completed | only the newest: `{a}` (the "on" results never appear) | direct list |
| a coding change, then the same code and toggle again | the older reply does not change the panel | the refresh after the change | `{a, g}` |
| a hierarchy move, then the same selection | the older reply does not change the panel | the reply that equals what is shown, then the refresh after the move | `{a, b, c}` |
| a stale error after repair and newer same-key requests | banner unchanged, list not cleared, no damaged message | the newest success | the five quotations of Raiz with subcodes |
| the old error and success handlers called late | panel unchanged | none | unchanged |
| project closure with outstanding replies (running, and already waiting) | the old reply discarded | none | empty, lock free |
The invariant checked by `Trace.violations()` in every one of these tests: a retrieval reply delivered after a newer retrieval (or a closure) was
submitted leaves the panel exactly as it was. Valid current replies are still displayed, a stale error never clears newer results, and normal coding
and hierarchy refreshes remain correct (the existing coding, removal, code-move and hierarchy tests all pass).

## 5. Tests
New, in `tests/ui/test_ui_code_tree_integrity.py` (Part 3): the six sequences above (8 test cases with the two closure variants). Rewritten to the strict
contract (the new assertions are stricter; they encoded "an older reply with an equal key is shown first"): `test_code_a_then_b_then_a_with_a_change_in_between_ends_on_the_newest_results`,
`test_toggle_off_on_off_never_shows_the_other_setting`, the docstring of the module, and `test_rapid_code_and_toggle_changes_apply_only_the_latest` in
`tests/ui/test_ui_retrieval.py` (log now discarded x4, completed). `Computed` now signals even when the retrieval raises. Seeded-defect check (ad hoc,
restored): removing the request-identity condition gives 8 failures, not checking the sequence in the error handler 2 failures; removing the advance in
`_project_closed` gives none (redundant with generations, as stated above).

## 6. Native Windows smoke test
`tools/retrieval_smoke.py` (unchanged): native platform `windows`, visible window, **11 of 11 checks passed** (toggle, counts, rapid toggling, category,
exact navigation, damaged hierarchy refused and tree restored, worker ended, lock free). It exercises the changed response handling (rapid toggling, tree
reloads). Scripted, not manual accessibility or usability testing.

## 7. Quality gate
`.venv\Scripts\python.exe -I tools\check.py` on the final code, **exit 0, all 8 steps PASS**: source scan, research baseline, ruff format (157 files), ruff
check, mypy strict, import-linter (**8 contracts kept**), `pytest` **1478 passed, 2 skipped** (the same two symbolic-link skips; Stage 6b.1 was 1470, +8 new tests),
`pytest large` **46 passed**. This file and two documentation notes were written after the run; the gate does not scan them and no code changed after it.

## 8. Remaining risks
- A reply for the newest request can still be applied after the data changed again if the new change has not yet submitted its refresh (a change in flight): the
  panel then shows the state of the moment of the request until the change's own reply triggers a refresh. That is the intended order, not a stale reply.
- Replies of other panels (document list, quotations of the document, code tree) have their own checks (`_document_request`, binding identity, generation); only the retrieval panel was
  reviewed and changed here.
- The new tests drive private methods (`_reload_coded`, the window's own handlers); a future refactor of those names needs the tests updated.
- Not tested: assistive technology, keyboard-only operation, other display scales.
- Unchanged and open: the A9 remainder (document, group, attribute filters; context; tabs; export; comparative retrieval) and ADR-001 (highlighting).

## 9. Files
Edited: `src/aspicioqda/ui/main_window.py`, `tests/ui/test_ui_code_tree_integrity.py`, `tests/ui/test_ui_retrieval.py`, `docs/architecture/ARCHITECTURE.md`,
`docs/evidence/stage-6b1/STAGE6B1_EVIDENCE.md` (corrections). New: this file.
