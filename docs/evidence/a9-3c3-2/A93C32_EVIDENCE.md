# A9.3c3.2 evidence: modal focus restoration and minimum-width regression

Branch `m1/a9`, built on `f46659ed8b116168b87cc0ac8df4ebf46dc9817e` (A9.3c3.1). Scope: the two verified, pre-existing
defects of A9.3c3.1 section 7 / 9 and nothing else. **Changed files: `src/aspicioqda/ui/main_window.py` (the only
production file), the new test module `tests/ui/test_ui_a93c32_modal_focus.py`, and this document.** No existing test,
tool, threshold, schema, worker, Unicode or dependency was touched. Status words: **PASS**, **FAIL**, **NOT VERIFIED**,
**FACT** (observed) and **HYPOTHESIS** (not established).

## 1. Verified baseline

* Branch `m1/a9`, HEAD `f46659ed8b116168b87cc0ac8df4ebf46dc9817e`, working tree clean, checked before anything else.
* `.venv\Scripts\python.exe -I tools\check.py` on the **untouched** tree, run to the end before any repository edit
  (exit 0, 22 min 33 s): source scan, research baseline, ruff format, ruff check, mypy, import-linter, pytest and
  pytest large all PASS (pytest large: 85 passed). **No abrupt pytest exit occurred**; no retry was needed.
* Native environment as in A9.3c3 / A9.3c3.1: Windows 11, PySide6 / Qt 6.12.0, platform `windows`, primary display
  1536 x 864, device pixel ratio 1.25. Offscreen: Qt `offscreen`, Fusion style.

## 2. Reproduction before any change (native, synthetic project, throw-away probe in the session scratchpad)

Window 500 px wide (set after the project was open, above the declared minimum 473), project open with three documents,
**no current document** (`documents.currentRow() == -1`), the documents list holding the focus. A modal window was opened
and closed (a bare `QDialog.exec()`, and the real retrieval-details window).

| Measurement | Before the modal | After the modal, untouched code |
|---|---|---|
| Current document | none (row -1) | **row 0** (nobody chose it) |
| Requests generated | 18 in the log | **+6**: `LoadDocumentAttributes` and `LoadDocument`, each queued / running / completed |
| Focus origin / destination | documents list | documents list again; focus-in reasons seen: `ActiveWindowFocusReason` (bare modal), `OtherFocusReason` (details window: the program restoring the focus) |
| Window width | 500 | **545 and it stays 545** |
| Window `minimumSizeHint` | 473 | **545** during the load (back to 473 afterwards) |
| Header-row minimum width | 394 | **527** during the load |
| Busy indicator | empty, hint 0 | `Cargando... (en espera)`, minimum hint **133** px |
| Project status label | minimum hint 204, width 538 | width shrinks while the busy label grows |

The same happened for the bare modal and for the details window (the details window itself asks for nothing).

**Legitimate load with the longest existing busy message** (`Migrando el proyecto (copia verificada, migracion y
comprobaciones)... (5 en espera)`; a real `setCurrentRow(0)` with that text in the indicator): the window went from 500 to
**896 px**, `minimumSizeHint` 896, header minimum 878, busy minimum hint **484**. So the width problem exists without any
unintended load, and preventing the load alone would not have fixed it (the premise of the task, confirmed).

## 3. Confirmed root causes

1. **Selection.** `QAbstractItemView::focusInEvent` makes the first visible row current when the view gets the focus with
   no current row, for every reason except a mouse click. After a modal window closes the main window is activated again,
   the list gets `ActiveWindowFocusReason` (or the program's own focus restoration, `OtherFocusReason`) and
   `currentItemChanged` -> `_document_selected` queues the load. **FACT** (event reasons logged, stack as in A9.3c3.1).
2. **Width.** `status_label` and `busy_indicator` were plain `QLabel`s: a `QLabel`'s minimum size hint is its text width.
   The header row (project status, "Autoria activa:", combo, busy indicator) is a `QHBoxLayout` of the central widget, so
   its minimum became the window's minimum whenever it exceeded the splitters' (455 + margins = 473). A window narrower
   than the temporary minimum is forced wider and does not shrink back. **FACT.**

## 4. The production correction (`src/aspicioqda/ui/main_window.py`, 56 insertions, 3 deletions)

* **`_StatusLabel(ElidedLabel)`**, used for `status_label` and `busy_indicator` (same object names, still `QLabel`s,
  `text()` unchanged). It is the existing `ElidedLabel` of the A7.6 filter row: one line of constant height, text elided on
  the right, **minimum width 0**, whole text kept as `text()`, tooltip and accessible name (the base class' `setText`).
  It asks for the text's width as its *preferred* width (rounded up, as `_AbridgedLabel` does) and calls `updateGeometry()`
  on every text change. The last point was found by a native test of this increment: without it the layout kept the width of
  the previous (empty) text and a new busy message was painted as `Cargand...`: the busy state would have been hidden.
* **`MainWindow.eventFilter`**, installed on the documents list only. For a `FocusIn` with reason `ActiveWindowFocusReason`,
  `OtherFocusReason` or `PopupFocusReason`, **and only while no document is current**, the list runs the focus-in of its
  scroll-area base (`QAbstractScrollArea.focusInEvent`) and the event is consumed: the view skips only its automatic "first
  row becomes current". Tab, Shift+Tab (`TabFocusReason`, `BacktabFocusReason`) and the mouse reach the view unchanged;
  while a document is current nothing is filtered; the keyboard (Up/Down), mouse click, filters and hidden rows are Qt's and
  `DocumentList.moveCursor`'s own, untouched (with no current row Down goes to the first visible row).
* Not changed: layouts, rows, splitters, the central viewer and right-column allocation, the header's contents, the worker,
  `_document_selected`, the request machinery, `document_list.py`, `filter_dialog.py`.
* No documented selection contract was redefined: the docs have no statement about the list's focus-in selection, and the
  person's own moves (Tab, mouse, keys) behave as before. **Product consequence to be aware of:** coming back to the
  application (Alt+Tab, or a modal closing) with the list focused and nothing chosen no longer loads the first document;
  the first Down key or click does.

## 5. After, native, same probe

| Measurement | Bare modal | Details window | Legitimate load, longest busy text |
|---|---|---|---|
| Current document | -1 before and after | -1 before and after | 0 (the person's selection) |
| Requests | 18 -> 18 | 18 -> 18 | the real load |
| Window width | 500 -> 500 | 500 -> 500 | 500 -> 500 (was 896) |
| Window `minimumSizeHint` max over time | **473** (was 545) | **473** | **473** (was 896) |
| Header-row minimum max over time | **190** (was 527) | **190** | **190** (was 878) |
| Busy minimum hint | 0 (was 133) | 0 | 0 (was 484) |

## 6. Tests

`tests/ui/test_ui_a93c32_modal_focus.py`, 22 tests (20 run offscreen, 2 only natively), synthetic project only.

* Incidental focus-in (3 reasons) with no current document: no selection, no load, no request, text empty. Tab and Backtab
  still select and load the first document. Incidental focus with a current document changes nothing.
* Keyboard Down / Up still walk the documents and load them; a mouse click still selects and loads; a hidden first row
  (navigator filter) is still skipped by the keyboard; a close and reopen of the project starts with nothing chosen.
* Header labels have minimum width 0 for the longest, repeated and 600-character texts; busy text and a long project name
  change neither the header minimum nor the window minimum; whole text kept as text, tooltip and accessible name; the text is
  fully visible when there is room and elided (one line, same height) when there is not.
* A legitimate load with the longest busy text keeps the width and the minimum.
* A real modal window and the real details window: no selection, no request, no busy text, width and minimum unchanged over
  400 ms (the observed 473 -> 545 failure and its persistence), the text untouched, **the project file and its `-wal` file
  unchanged** (SHA-256 / size), the details window closed.
* Native only: the modal close really gives the list an incidental focus-in (otherwise the test proves nothing), loads
  nothing, and the focus ends on the list; a window set to 500 px stays 500 px.
* The window width used is "minimum + 27" so the tests are valid on both platforms (500 px natively; offscreen the minimum
  is about 920 px because of the font).

**Offscreen limitation (as in A9.3c3.1):** the offscreen platform does not restore the focus after a modal window, so the
offscreen tests send the `FocusIn` event by hand with each reason; the real restoration is exercised by the two native tests.

### Mutation checks (production code temporarily broken, then restored byte for byte)

| Mutation | Native | Offscreen |
|---|---|---|
| `status_label` / `busy_indicator` back to plain `QLabel` | 5 new tests FAIL (hints, header minimum, accessible name, busy visibility, legitimate load) | the same 5 FAIL |
| Incidental reasons removed from the filter (the list selects again) | 9 new tests FAIL (incl. both native modal tests) | 5 FAIL |

With only the focus filter removed the three A9.2f geometry tests still pass natively: the label correction alone removes
the minimum-width growth, the filter alone removes the unintended load; each has its own tests.

## 7. Existing A9.2f native geometry tests (unchanged, unmodified)

`tests/ui/test_ui_a92f_retrieval_details.py::test_geometry_is_unchanged_by_opening_and_closing_the_details[size0|size1|size2]`
(1024x576, 1100x520, 1280x720): **before** 3 failed natively (473 -> 545, A9.3c3.1 section 6); **after** PASS. Whole module
natively **29 passed** (was 26 passed, 3 failed); offscreen 29 passed. Thresholds and expectations untouched.

## 8. Other verification

| Check | Result |
|---|---|
| Native A9.3 modules (`a93c3` journey and geometry, `a93c2b1`, `a93c2b2`, `a93c2b3`) and `a92e` | **233 passed** |
| Native smoke `tools\gui_smoke_a92d.py` (scratch outside the repository), 2 runs | **262 / 262, exit 0, no failed check, both runs** |
| Whole `tests/ui` natively, with the change | 826 passed, **4 failed** |
| Whole `tests/ui` natively on an `git archive` export of the baseline `f46659e` | 804 passed, **the same 4 failed** |

The four native-only failures are **identical on the baseline** (they are not caused by this increment, not new):
`test_ui_a76_geometry` `...never_changes_the_geometry...[0.5-size1]` and `[0.999-size1]`,
`test_ui_attributes::test_the_attribute_panel_uses_the_full_width_at_1280_pixels_and_has_its_own_actions` (the window gets
less than the requested 1280 px on this 1536-px display; passes alone, fails in the full native run, on baseline and with the
change), and `test_ui_large_document::test_a_selected_quotation_is_painted_with_the_emphasis_colour` (native pixel check).
The three a92f geometry tests do **not** fail in the baseline's whole-directory native run but do when the module is run
alone (A9.3c3.1): order-dependent timing, which this change makes irrelevant. The difference 826 - 804 = 22 is this module.
All of these are documented as native-only, outside the offscreen gate, and were not touched.

## 9. Quality gate

`.venv\Scripts\python.exe -I tools\check.py` on the final tree (all three files of this increment on disk, the evidence
document in its text before the last edit of sections 9 and 10), exit 0, 15 min 05 s, no abrupt pytest exit, no retry:
source scan PASS, research baseline PASS, ruff format PASS (263 files), ruff check PASS, mypy PASS (197 source files),
import-linter **8 contracts kept, 0 broken**, pytest **3030 passed, 5 skipped, 85 deselected** (467.92 s), pytest large
**85 passed** (432.21 s). Against the baseline (3010 passed, 3 skipped): +20 passed (the offscreen tests of this increment)
and +2 skipped (its two native-only tests, skipped offscreen by design).

## 10. Final state

The two verified defects are corrected natively (sections 5 and 7), no legitimate document navigation changed (keyboard,
mouse, Tab, filters, hidden rows, close and reopen), the three A9.2f geometry tests pass natively unchanged, and the whole
gate passes. The evidence text was edited after the gate (sections 9 and 10 only); the meta, format and lint checks of the
changed Python files were not affected.

## 11. Unresolved limitations and A9.3d items

* The four native-only failures of section 8 remain (pre-existing, native-only, untouched, out of this scope).
* The intermittent pytest process termination is **not reproduced and unresolved** (not seen in this increment's baseline gate).
* Native smoke remained 262 / 262 in the two runs here; the single unexplained failed run of A9.3c3.1 section 5 is unchanged.
* Alt+Tab / modal return with nothing chosen no longer loads the first document (section 4): it is the intended behaviour of
  this increment; confirm it in A9.3d manual acceptance.
* Still open for A9.3d (A9.3c3.1 section 10): manual Menu key / Alt+Enter / keypad Enter check; Narrator / NVDA / 200 % /
  high contrast; the icon-only **Ampliar contexto** decision; header compaction of the overview; the 572 px main-window
  minimum height against a 544 px usable area.
