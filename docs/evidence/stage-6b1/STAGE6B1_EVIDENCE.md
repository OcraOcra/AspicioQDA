# Stage 6b.1 evidence: code-tree integrity and retrieval freshness

Status: **implemented and verified.** Branch `m1/stage-6b`, on `4acf8f1fd02a5cce66cd52846e3c23f0289ad353` (Stage 6b); written 2026-11-08.
No schema, ADR, ROADMAP or MVP_SCOPE change, no new dependency, no new researcher-facing feature. ADR-001 stays unresolved and no
highlighting code changed. Synthetic data only. "Not measured" means exactly that.

## 0. Read this first
| | |
|---|---|
| **Can a damaged hierarchy reach an open project?** | **Yes for a cycle; also for a missing parent that appears while the project is open.** The open-time check is the *fast* integrity check: it includes the foreign-key check (a missing parent in a closed file is refused at open as "damaged": verified) but looks for **cycles only in the full check**. A project with a cycle written outside the application therefore **opens** (verified), and any reader of the hierarchy must validate. The application itself cannot create either defect (`insert_code`, `check_code_change`, the foreign key and the self-parent check). |
| **Before** | `queries.code_hierarchy` walked down from the roots and **silently left out** every code not reachable from them (a cycle, or a subtree below a missing parent), returning a partial tree as if complete. The code tree, retrieval with subcodes and the codebook export each had (or lacked) their own check. Its recursive walk also could not exceed Python's recursion limit (a 1,500-level chain would have raised `RecursionError`). |
| **After** | One validator and traversal, `app/hierarchy.py` (`validated_children`, `preorder`), is used by the code tree, by retrieval with subcodes and by the codebook export. A missing parent, a cycle or any unreachable code refuses the **whole** result with `IntegrityError(INVALID_STORED_RECORD, reason=code_hierarchy)` (at most 20 ids), nothing is repaired or written, and the traversal is iterative. The window clears the tree and everything derived from it and shows an accurate Spanish message. Valid trees keep exactly the same order and depths. |
| **A-B-A stale reply** | **No defect found.** The existing safeguards are sufficient (proof in section 3) and the retrieval implementation was **not changed**. The scenarios were turned into regression tests. **Corrected in Stage 6b.2: a stale-display defect was in fact reproducible (an older reply with an equal code and toggle was shown before the newest reply) and was fixed.** |

## 1. Code hierarchy integrity
- `app/hierarchy.py`: `validated_children(codes)` (missing parent -> error; any code unreachable from the roots -> error; siblings ordered by exact
  code-point name then id) and `preorder(children, parent, first_depth)` (iterative, with a visited set as a second guard).
- `queries.code_hierarchy` now returns `preorder(validated_children(codes))` (same `CodeNode` fields, order and depths) and raises for a damaged
  hierarchy. `retrieval._descendants` reuses the same two functions (its own checker was removed), and `exports.codebook_export` replaced its inline
  check and recursive numbering by them (the numbering is unchanged: `1`, `1.1`, `1.2.1`, ...; its existing tests all pass). Error ids are reported
  identically by all three (tested: the same set of codes).
- Window: `LoadCodes` now has an error handler. On a refusal it clears the tree (`clear_codes`), calls `_code_selected(None, None)` (so the coded list,
  counts and code-dependent actions are cleared too) and shows: "La jerarquía de códigos del proyecto está dañada (un código sin superior o un
  ciclo). No se muestra el árbol de códigos para no presentar una jerarquía incompleta como completa; compruebe la integridad del proyecto.
  (INVALID_STORED_RECORD)". Other errors use the generic refusal or internal text. Nothing in the project is touched; the documents remain usable;
  closing the project or the window stays safe (tested). Tree ordering, expansion and selection for valid trees are unchanged; codability rules and the
  project-open integrity checks are unchanged.
- Not changed on purpose: the open-time check (a cycle there would refuse projects that are otherwise readable; the readers now fail closed instead).

## 2. Tests (all synthetic)
`tests/app/test_app_code_tree_integrity.py` (13): valid tree order and depths equal the pre-change recursive algorithm applied to the raw rows (three roots,
four levels, equal names under different parents, precomposed / decomposed / astral names); empty and one-code codebooks; a 1,500-level hierarchy works for
the tree and the export; five damage shapes (2-cycle, 3-cycle, cycle below a category, missing parent, orphan subtree) refused by **all three** readers with
`code_hierarchy`, the same ids, rows and file bytes unchanged; the reported ids for a cycle are exactly the unreachable codes; more than 20 damaged codes
report at most 20; repairing the file outside gives the identical tree again (no state is kept); a project with a cycle **opens** and then refuses; a project
with a missing parent is **refused at open**.
`tests/ui/test_ui_code_tree_integrity.py` (11): valid tree renders as before; a cycle found while open clears the tree, the coded list, the counts, the toggle
and code-dependent actions, shows the exact message, leaves the file byte-identical and the documents usable; the tree returns identical after an outside repair;
a missing parent; a project opened with a cycle shows no tree, closes and releases the lock; closing the window while the tree load is held applies nothing;
and the freshness tests of section 3.
Seeded-defect check (ad hoc, restored afterwards): ignoring the toggle in the freshness check, ignoring the code in it, and not clearing the tree on failure were each
caught by these tests (2, 2 and 3 failures).
No existing test was changed, weakened, skipped or deselected; all 244 existing app and UI tests passed after the validator was shared.

## 3. Retrieval freshness: why an obsolete reply cannot replace newer results
**Superseded by Stage 6b.2 (`docs/evidence/stage-6b2/STAGE6B2_EVIDENCE.md`).** The argument below was too weak: it accepted that an older reply whose code and toggle equal the current ones is shown for a moment before the newest reply. Stage 6b.2 reproduced that as a stale-display defect and corrected it with a per-panel request sequence; the tests of this section that encoded the tolerant behaviour were replaced by strict ones.

Facts (read in `main_window.py` and `worker.py`, then tested):
1. The worker is one thread running requests **in submission order**; replies are emitted in that order and Qt delivers them in that order to the window.
2. A retrieval reply is applied only if the selected code **and** the toggle still equal the request's (`_retrieval_is_current`); otherwise it is logged "discarded".
3. Every change of the code or the toggle, and every change that can alter the results (applying or removing a coding, moving or editing a code, a code-tree reload) submits a **new**
   retrieval *after* the change (`_code_selected`, `_include_subcodes_toggled`, `_refresh_codings`, `_refresh_codebook`), so the newest retrieval always carries the current key.
4. Hence the last reply to arrive is the reply to the newest retrieval and it is applied; an older reply can be applied only **earlier** in the sequence and is then replaced. A reply that
   was computed before a change but whose key equals the current one (A -> B -> A, off -> on -> off, a refresh with an unchanged key) is therefore at worst shown **for a moment**, never
   instead of the newer results. A project closure starts a new generation, so every earlier reply is discarded whether it was still running or already waiting.

Tests (`test_ui_code_tree_integrity.py`) build exactly those sequences, with the first reply **already computed and waiting in the window's event queue** while newer requests are submitted, and
record what the list shows at each application: code A -> B -> A with a coding change in between (first reply `{a}` applied for a moment, the reply for B discarded, final `{a, g}` = the data after the change);
toggle off -> on -> off (the "on" setting is never shown; replies completed, discarded, completed); a code move while the toggle is on and the code is unchanged (first reply with five quotations,
then the three after the move); closing the project during a pending retrieval, both while it is still running on the worker and while its reply is already waiting (discarded; reopening shows nothing left over).
Conclusion: the production retrieval code is unchanged. Residual, accepted behaviour: a stale reply with an equal key can be on screen for the few milliseconds before the newest reply is applied.

## 4. Native Windows smoke test (`tools/retrieval_smoke.py`, extended)
Native platform `windows`, visible window: **11 of 11 checks passed**: the 8 Stage 6b checks (toggle, counts, rapid toggling, category, exact navigation, worker ended, lock free) plus: after a cycle
is written into the file outside the application, a tree reload leaves the tree, the coded list and the counts cleared and shows the refusal message with `INVALID_STORED_RECORD` (screenshot checked:
the message is readable and the tree and panels are empty, the toggle is disabled); after the original parent is restored outside, a reload brings the whole tree back (5 codes). This is a scripted smoke test,
not manual accessibility, screen-reader or keyboard-only testing.

## 5. Quality gate
`.venv\Scripts\python.exe -I tools\check.py` on the final code, **exit 0, all 8 steps PASS**: source scan (no forbidden patterns, including the character-escape rule), research baseline, ruff format (157 files), ruff check, mypy strict, import-linter (**8 contracts kept**, 0 broken), `pytest` **1470 passed, 2 skipped** (the same two symbolic-link privilege skips; the Stage 6b baseline was 1446 passed: +13 application and +11 UI tests), `pytest large` **46 passed** (unchanged). This evidence file and two small documentation edits were written after the run; the gate does not scan them and no code changed after it.

## 6. Remaining gaps
- A9 remainder (unchanged): retrieval by document, group and attribute (A7 first), quotations in context, tabs, retrieval export, comparative retrieval (A11).
- The open-time check still does not look for cycles (by design here); a damaged hierarchy is detected when the tree or a retrieval reads it, or by the full integrity check.
- The message tells the user to check the project's integrity; there is no in-application repair and none was added (data is never repaired automatically).
- Not tested: assistive technology on the new message and the empty tree, keyboard-only operation, other display scales.
- ADR-001 (highlighting) remains unresolved; the isolated experiment is on `m1/highlight-experiment`.

## 7. Files
New: `src/aspicioqda/app/hierarchy.py`, `tests/app/test_app_code_tree_integrity.py`, `tests/ui/test_ui_code_tree_integrity.py`, this file.
Edited: `src/aspicioqda/app/queries.py`, `src/aspicioqda/app/retrieval.py`, `src/aspicioqda/app/exports.py`, `src/aspicioqda/ui/main_window.py` (tree failure handler),
`src/aspicioqda/ui/messages.py`, `tools/retrieval_smoke.py`, `docs/architecture/ARCHITECTURE.md`, `docs/evidence/stage-6b/STAGE6B_EVIDENCE.md` (pointer).
