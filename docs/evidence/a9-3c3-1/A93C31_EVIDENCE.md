# A9.3c3.1 evidence: native acceptance harness reconciliation

Branch `m1/a9`, built on `61308d4ed525c55e7523c6f60dfa066976d6e24a` (A9.3c3). Scope: (1) reconcile the stale
scenario 17 of the native smoke tool with the approved A9.3 context-menu entry; (2) diagnose, without changing anything,
the three native-only failures of `test_geometry_is_unchanged_by_opening_and_closing_the_details`. **Changed files: one
tool (`tools/gui_smoke_a92d.py`, scenario 17 only) and this document. No production file, no existing pytest file, no
threshold, size policy or minimum dimension was touched.** Status words: **PASS**, **FAIL**, **NOT VERIFIED**,
**FACT** (observed, reproducible) and **HYPOTHESIS** (not established).

## 1. Verified baseline

* Branch `m1/a9`, HEAD `61308d4ed525c55e7523c6f60dfa066976d6e24a`, working tree clean, checked before anything else.
* `.venv\Scripts\python.exe -I tools\check.py` on the **untouched** tree, run to the end before any repository edit (exit 0,
  20 min 30 s): source scan, research baseline PASS; ruff format (260 files already formatted), ruff check PASS; mypy
  (196 source files, no issues) PASS; import-linter **8 contracts kept, 0 broken**; pytest **3010 passed, 3 skipped, 85
  deselected** (503.22 s); pytest large **85 passed** (721.77 s). Identical to the reported baseline. **No abrupt pytest
  exit occurred**; no retry was needed.
* Native environment (as in A9.3c3 section 2): Windows 11, PySide6 / Qt 6.12.0, platform `windows`, style `windows11`,
  Segoe UI 9.75 pt, primary display 1536 x 864 (usable 1536 x 816), device pixel ratio 1.25. Offscreen: Qt `offscreen`
  platform, Fusion style, wider font.

## 2. The actual context-menu contract (read from the code and from the live popup)

`main_window.py` adds the four actions to `coded_quotations` in this order (lines 970-976): `action_view_context`
(**Ver contexto de la cita**, shortcuts Alt+Return / Alt+Enter, widget-scoped), `action_filter_retrieval`
(**Filtrar citas...**), `action_clear_retrieval_filter` (**Quitar filtros de citas**), `action_retrieval_details`
(**Detalles de la recuperacion...**). The **Filtros** button's own `QMenu` (lines 1979-1983) holds only the last three, in the
same order and **without** the context entry. The live native popup (probe, scratch copy of the tool) listed exactly the four
texts above as enabled, in that order, and `activeAction()` is `None` when the popup opens, so the first Down selects the
first enabled entry.

## 3. Exact original smoke failures (native, untouched tool)

`tools\gui_smoke_a92d.py --scratch <new folder outside the repo>`: **227 of 233 checks passed, 6 failed, exit 1**, all in
scenario 17 (A9.2f keyboard-only details):

1. "the menu offered all three entries to the keyboard": actual enabled list was the **four** entries above.
2. "the details opened from the list's menu with the keyboard only": None.
3. "the details window has the focus on its read-only text, and Tab reaches Cerrar": all None.
4. "the whole information equals the oracle's": None (no window opened).
5. "the whole text equals the existing complete labels exactly": no text.
6. "the scenario ran to its end": `AssertionError: condition not reached in time` at `run_details:1568` (the Filtros-button
   wait), after a scripted-dialog `IndexError: pop from empty list` in the filter-dialog driver.

**Refined cause (FACT, probe).** The scenario pressed Down three times and Return for every menu. On the list's four-entry menu
the third Down lands on **Quitar filtros de citas** (trail: context, filter, clear), so Return **cleared the active
filter**. The Filtros-button menu that the scenario opens next then had **Quitar** disabled, so its three Downs wrapped
around (filter, details, filter) and Return opened **Filtrar citas**, whose dialog had no scripted answer (the
`IndexError`). A9.3c3 section 12c said the list "lands on Filtrar citas"; that was the button menu, one step later. The
conclusion (the scenario is stale, not the product) stands. Because the exception aborts the scenario chain
(`run_scenarios`, `run_compact`, `run_details`, `run_ghost` share one `try`), the remainder of scenario 17 and the ghost
scenario never ran, which is why the total was 233 and not 261.

## 4. Minimal expectation adjustments (only `tools/gui_smoke_a92d.py`, inside `run_details`)

* Keys of the **list** menu: four Downs then Return (**Detalles**); keys of the **Filtros button** menu: three Downs then
  Return (unchanged behaviour for that menu). The one shared `keys` tuple became `list_keys` / `button_keys`.
* The "menu offered all entries" check now expects the **four** texts with **Ver contexto de la cita first**.
* One check **added**, not removed: the four enabled popup entries are the window's own `QAction` objects
  (`action_view_context`, `action_filter_retrieval`, `action_clear_retrieval_filter`, `action_retrieval_details`), by
  **identity and order**, not by wording.
* The popup report now carries the action objects (`enabled_actions`); a small `shown()` helper keeps them out of the failure
  details so a failing check prints a stable, readable report (the first version printed only one field, which hid the cause of
  the failure in section 5).

Preserved unchanged: keyboard access to the details from the list and from the Filtros button, the real focus restoration to
the list and to the button, dialog opening and closing, the oracle-exact text, the empty / failed / unfiltered states, the
no-request / no-sequence / no-layout-change check, and every other scenario. No assertion was removed, skipped or weakened and no
keyboard step was replaced by the mouse. Alt+Enter context activation and Enter navigation are **not** smoke checks; they are
covered by the A9.3c2b2 / c3 pytest modules, which pass natively (section 6).

## 5. Native smoke, before and after

| Run | Result |
|---|---|
| Before (untouched tool) | 227 / 233, 6 failed (section 3), exit 1 |
| After, first run (checks as in section 4 but with a one-field failure detail) | **233 / 236**: the list path passed; **3 checks failed on the Filtros-button path** ("button's menu opened", "same whole text opened from the Filtros button", "scenario ran to its end" at `back_to`), exit 1 |
| After, same logic with the `shown()` detail, runs 1 to 7 | **262 / 262, exit 0 in every run** (7 consecutive) |
| After, run 8 (immediately before the commit, same tree as committed) | **262 / 262**, exit 0, no failed check |

* 262 = the 261 checks of the A9.2f acceptance (A9.2f evidence) + the one identity check added here. All other scenarios (1 to
  16, ghost, shutdown, integrity) passed in every one of the seven green runs.
* **UNRESOLVED (FACT of one occurrence, cause unknown).** The first run after the edit failed on the button path and
  **did not reproduce in the seven following runs, with the same checks**. Its failure details were lost (see the `shown()` note).
  The button path (Space on the Filtros button, popup polled by a 300 ms timer, wait for focus return) depends on native
  window activation and popup timing. **HYPOTHESIS:** a timing / activation race of the scripted popup driver (for example a
  foreground change during the run). Not established; not retried away silently; no code change was made for it. Treat the
  native smoke as a strong but not perfectly deterministic acceptance tool until a failing run is captured with its full detail.

## 6. Native A9.2f geometry failures: exact values

`tests/ui/test_ui_a92f_retrieval_details.py::test_geometry_is_unchanged_by_opening_and_closing_the_details[size0|size1|size2]`
(sizes 1024x576, 1100x520, 1280x720). Native, fresh process, `-X faulthandler`:

* **3 failed, 26 deselected**, in **3 of 3 repeated runs** (deterministic), identical values every time. Whole module native:
  **26 passed, 3 failed**. Offscreen: **3 passed** (whole module **29 passed**).
* The first differing element is index 1 of the tuple (`hint_set(window)`), at `test_ui_a92f_retrieval_details.py:590`:

| Widget minimum size hint | Before opening | After closing |
|---|---|---|
| `window` | 473 x 572 | **545** x 572 |
| `central` | 473 x 520 | **545** x 520 |
| outer splitter / inner splitter / navigator / right column | 455x445 / 376x330 / 153x304 / 155x330 | unchanged |

Window size, text viewport, coded list height, counts height, painted texts, heading size and button size are in the same
tuple; only the minimum width hint of the window and the central widget differ (the later index of the same tuple,
`window.minimumSizeHint()`, carries the same 473 -> 545).

Offscreen, for comparison, the window minimum hint is **920** px wide throughout (diagnostic), unaffected.

## 7. Root cause (established by diagnostic experiments; nothing in the repository was modified)

Throw-away tests outside the repository (scratchpad copies that import the A9.2f helpers) walked every descendant widget's
`minimumSizeHint` before and after the same action. **FACTS:**

1. The widgets that change are `busyIndicator` (the `QLabel` at the end of the header row: hint 0 -> **133** px, its text goes
   from empty to `Cargando... (en espera)`) and `projectStatus` (width 816 -> 683); the header row
   (`projectStatus`, "Autoria activa", author combo, `busyIndicator`) then needs about 527 px, more than the splitter's
   455 + margins (473), so the window's minimum width is the header row's: **545**.
2. The busy text is not caused by the details window. Opening **any** modal window does it: a bare empty `QDialog(window)`
   shown with `exec()` produces the same `LoadDocumentAttributes` and `LoadDocument` requests, queued at the moment the modal
   returns. Waiting 300 ms without a modal produces nothing (control). The details window itself requests nothing.
3. Mechanism: natively the modal takes the activation; when it closes the main window is re-activated and the application
   focus goes back to the documents list. With **no current row** (`documents.currentRow() == -1`) Qt's item view selects
   row 0 on focus-in; `currentItemChanged` -> `_document_selected` queues the load (stack captured: one call, from the
   event loop after `exec()`). Controls: with a current document first (row 0 already current) -> **0 calls, 0 requests, hint
   473 after**; with the focus on another widget (`codedQuotations`) -> **0 calls, 0 requests, hint 473 after**.
4. Offscreen the application focus is **not** restored after a modal (`focusWidget()` is `None` afterwards), so there is no
   focus-in, no request and no busy text; independently, the offscreen minimum width (920 px) is far above the header row, so
   even a busy label could not move it. The offscreen pass therefore does not exercise this path at all.
5. Historical reproduction: an `git archive` export of **`a16c113`** (A9.2f), run with its own `src` (the import path was
   checked: `aspicioqda` resolved to the export) and its own test, natively: **the same three failures with the same 473 ->
   545 values**; offscreen **3 passed**. No history or other project was modified; the export lived in a temporary folder
   outside the repository. So the failure is not from A9.3 (it predates it), matching A9.3c3.
6. **User-visible consequence, demonstrated natively (diagnostic):** with the window set to 500 px wide (above the declared
   minimum of 473) and no current document, closing any modal window made the minimum hint pass 545 for one event-loop turn
   and the **window width was forced from 500 to 545 px and stayed at 545** after the hint returned to 473 (the window does
   not shrink back).

Other contributors considered: display scaling (125 %, device pixel ratio 1.25; the values are logical pixels and identical at
all three sizes: not the cause); font metrics (they decide the label width, 133 px natively, and why offscreen is masked);
window activation (it is the trigger, point 3); geometry timing (the label exists only while a request is queued or running,
a few milliseconds; the test measures right after the modal returns, so it sees the queued state in 3 of 3 runs; a faster
worker could in principle hide it, not observed). Unexplained and not investigated: in the diagnostic the (1280, 720)
parametrization of an already-running process reported a window of 1024 x 576 (a requested size not honoured there); the
pytest failure is the same for all three sizes, so it does not matter for the cause.

## 8. Classification

| Item | Class |
|---|---|
| Smoke scenario 17 six failures | **Corrected obsolete smoke expectation** (section 4); 262 / 262 in seven consecutive runs |
| One failed run of the corrected smoke (233 / 236) | **Unresolved**, not reproduced, cause unknown (section 5) |
| The three native A9.2f geometry failures | **Unresolved legacy native-test failure, root cause established.** Not fixed; the test, thresholds and production code are untouched |
| The test's assumption ("opening and closing a modal changes no layout and requests nothing") | **Test-environment limitation** (valid offscreen only, because offscreen never restores focus and its minimum width masks the header row) **and** evidence of a production defect below |
| Header minimum width depends on the transient busy label; a modal can load a document by itself; a window narrower than 545 px is forced to 545 and stays there | **Verified production defect, pre-existing (A9.2f and earlier), independent of A9.3**, low frequency (window between 473 and 545 px, or the 72 px growth if the window is tight) and low severity, but real and reproducible |

Not called harmless merely because it predates A9.3.

## 9. Separate correction needed (proposed, **not applied**, needs your approval in its own increment)

* **Location:** `src/aspicioqda/ui/main_window.py` line 812 (`busy_indicator`) and the header layout at lines 891-894; for the
  document load, the documents list's focus-in / current-row behaviour (lines 964-966, 978, `_document_selected`).
* **Justification:** the busy label should not change the window's minimum width (reserve or cap its width, elide it, or let
  its size policy ignore the text), so that no worker activity can resize the window; and closing a read-only window should
  not select and load a document the user never chose (for example by giving the list an explicit current-row policy).
  The right choice for the second item is a product decision.
* **Acceptance tests proposed:** (a) native-only: window at 500 px, no current document, open and close a modal window ->
  window width, minimum hint and the request log unchanged; (b) offscreen with a deliberately narrow splitter so the header
  row dominates: busy text -> minimum hint unchanged; (c) the existing A9.2f geometry test passes natively **without** changing
  its assertions. Re-run `test_ui_a92f_retrieval_details.py` natively and offscreen and the whole gate.
* **Existing test:** the A9.2f module docstring says "offscreen"; if the product behaviour were accepted as is, the test would
  need a native-aware variant. That is the decision to take, not a silent edit.

## 10. Prerequisites for A9.3d

1. Decide the item in section 9 (it affects any native acceptance that opens a modal window with no current document).
2. Keep the five A9.3c3 section 13 items that are not touched here: manual physical Menu key / Alt+Enter / keypad Enter check
   and the immediate-Escape observation; Narrator / NVDA / 200 % / high contrast; the icon-only **Ampliar contexto**
   decision; header compaction of the overview; the main window's 572 px minimum height against a 544 px usable area; the
   intermittent pytest exit (**seen once in this increment**, in final-gate attempt 1, section 11; the baseline gate and the
   retry did not show it).
3. Capture the full detail if the native smoke ever fails again (section 5).
4. A9.3c3 section 12c should be read together with this document: the smoke is reconciled; the geometry failure has an
   established cause but is not fixed.

## 11. Verification summary

| Check | Result |
|---|---|
| Untouched gate | PASS (3010 passed, 3 skipped, 85 large passed, 8 contracts kept) |
| Native smoke after the change | PASS 262 / 262 in seven consecutive runs; one earlier run 233 / 236 (unresolved, section 5) |
| Native A9.2f module | 26 passed, **3 failed** (the geometry tests; unchanged, section 6) |
| Offscreen A9.2f module | 29 passed |
| Native A9.3 modules (`a93c3` journey and geometry, `a93c2b2`) | 117 passed |
| Historical export `a16c113` native / offscreen | the same 3 failures / 3 passed |
| Final gate, attempt 1 (smoke edit and a first version of this document on disk) | source scan, research baseline, ruff format (261 files), ruff check, mypy (196 files), import-linter (8 kept) and pytest large (85 passed, 683.75 s) PASS; **pytest FAIL: the pytest process ended with no summary, no traceback and no failing test**, after about 55 to 60 % of the run, inside `tests/ui/test_ui_a93c1_context_worker.py` (the last line printed). No Windows Application-log event for `python.exe` and no new file in `%LOCALAPPDATA%\CrashDumps` in the preceding three hours. The full log is kept as `gate1_pytest_termination_evidence.log` in the session scratchpad (not in the repository; it holds no research content). |
| Final gate, attempt 2 (the one controlled retry, same tree) | **PASS**: ruff format 261 files, ruff check, mypy 196 files, import-linter **8 contracts kept, 0 broken**, pytest **3010 passed, 3 skipped, 85 deselected** (663.72 s), pytest large **85 passed** (698.72 s), exit 0 |

**Intermittent termination, second place.** This is the same class of event as A9.3c3 section 12 (a pytest process that
disappears without a traceback), now seen at a different test (`test_ui_a93c1_context_worker.py`, offscreen) than the
earlier a92f positions, and once in two complete gates of this increment (the untouched baseline gate did not show it). It is
**not reproduced, cause unknown, not fixed**, and the passing retry does not explain it; it remains an open risk of the gate
(hypotheses H1 to H4 of A9.3c3 section 12 are unchanged and unproven). The retry was the single one allowed; no test was
altered or skipped. This document was edited (text only) after attempt 2; the cheap meta, lint and format checks were re-run
afterwards (see the final report), the whole gate was not.
