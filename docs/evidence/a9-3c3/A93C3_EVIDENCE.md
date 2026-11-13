# A9.3c3 evidence: native Windows acceptance of the quotation-context experience

Branch `m1/a9`, built on `afe0300a3ed498b8873c03110adbad59961e74d3` (A9.3c2b3). Scope: verification, regression tests
and evidence for the complete A9.3 quotation-context experience (bottom overview, worker integration, context
navigation, modal "Ampliar contexto"). **No production file was changed** (`main_window.py`, `context_preview.py`,
`context_dialog.py`, `worker.py`, `app/context.py`, storage and Unicode modules are byte-identical to HEAD). No existing
test, tool or expectation was changed. Status words used below: **PASS** (observed and asserted), **FAIL** (observed
failing), **NOT VERIFIED** (not done, or not possible with the means used).

## 1. Verified baseline

* Branch `m1/a9`, HEAD `afe0300a3ed498b8873c03110adbad59961e74d3`, working tree clean (`git status` empty), checked first.
* `.venv\Scripts\python.exe -I tools\check.py` on the **untouched** tree, run to the end before any repository file was
  edited: source scan, research baseline, ruff format (256 files), ruff check, mypy (193 source files), import-linter
  (**8 contracts kept, 0 broken**) PASS; pytest **2973 passed, 2 skipped** (the two symbolic-link-privilege skips
  `test_location.py:285` and `test_locking.py:392`), 85 large tests deselected there; the large group **85 passed**.
  **No abrupt pytest exit occurred in this baseline run** (pytest 528.86 s, large 502.61 s).
* Final tree: see section 12b for the run after the new tests.

## 2. Exact tests and native environments

**Native environment.** Windows 11 Home 10.0.26300; PySide6 / Qt 6.12.0 (platform `windows`, style `windows11`, font Segoe
UI 9.75 pt); Python 3.15.2 (the repository `.venv`). Two displays are attached; the application runs on the primary one:
geometry 1536 x 864, usable area (`availableGeometry`) **1536 x 816**, device pixel ratio **1.25** (125 % scaling),
logical DPI 96. Offscreen runs use Qt's `offscreen` platform (Fusion style, wider font). A run on the native platform is
`ASPICIOQDA_UI_TEST_PLATFORM=windows` in a fresh pytest process (`tests/ui/conftest.py`); native windows are visible.

**New files** (all ASCII, LF; no new dependency, no new API of `src`):

| File | Content |
|---|---|
| `tests/ui/test_ui_a93c3_journey.py` | 26 tests: complete keyboard journey, the same with the mouse, historical revision, close and reopen, stored damage vs stale reference, A9.2f details beside the new menu entry, stored-Unicode matrix (14 exact-text cases, split and unavailable states, NFD / NFC / NBSP, 3 reading sizes) |
| `tests/ui/test_ui_a93c3_geometry.py` | 12 tests: three reference window sizes, G1, small usable screens (offscreen, 1 native-only), accessibility facts of the expand control, cost of a short visible label |
| `tests/ui/screen_probe_a93c3.py` | not a test module: the child process the small-screen tests run (it creates the application on a chosen screen and prints one JSON line) |
| `docs/evidence/a9-3c3/A93C3_EVIDENCE.md` | this file |

**Counts.** Offscreen (default): the two new modules **37 passed, 1 skipped** (the skip is the native-only small-screen test,
reason printed: "native Windows only"). Native: all **38 passed** (section 2b). The final gate is in section 12b.

**What "real Qt events" means here.** `QTest.keyClick` / `QTest.mouseClick` / `QTest.mouseDClick` are *Qt-level synthetic
events*: they pass through the application's shortcut map, focus chain and event filters, and the modal dialog runs its own
event loop for real, but they do **not** pass through the Windows message queue or the keyboard driver. A double-click is
sent as Windows sends it (click, then the double-click event; `QTest.mouseDClick` alone does not activate a row that was
not already current). The keyboard context menu is reached with the `QContextMenuEvent` (keyboard reason) that the Menu key
produces. **A physical Menu key was not pressed** and no OS-level input (`SendInput`) was injected (it would go to whatever
window is in the foreground): **physical Menu key: NOT VERIFIED.** The manual check is in section 13.

### 2b. Existing suites run natively (fresh process, `ASPICIOQDA_UI_TEST_PLATFORM=windows`, `-X faulthandler`)

Final tree, two fresh processes: the two new modules **38 passed** (19 s); the existing suites `test_ui_a93c1`, `a93c2a`,
`a93c2b1`, `a93c2b2` (79), `a93c2b3` (66), `test_ui_a92e_retrieval_compact`, `test_ui_a92f_retrieval_details`,
`test_ui_retrieval`: **344 passed, 3 failed** (104 s). The 3 failures are all
`test_ui_a92f_retrieval_details.py::test_geometry_is_unchanged_by_opening_and_closing_the_details[*]` and are **pre-existing
and unrelated to A9.3** (section 12c). (An earlier combined native run, before the last new test was added, gave 381 passed, 3
failed, the same three.) Everything else passed natively. The native smoke tool is in section 12c.

### 2c. Mutation checks (in memory; no production file was edited)

Nine behaviours were broken by monkeypatching the production classes in a throw-away runner and running the new journey module
against each: loading state keeps the old text, stale replies accepted, NFC normalization of the inserted text, NBSP replaced
by a space, "Volver" not returning the focus, **Ir a la cita** doing nothing, an extra context request on expand. **Seven are
detected** (each fails the journey or the matrix test). **Two survive**: `_escape_in_preview` always leaving the page, and
`_restore_focus_after_dialog` doing nothing. Both only matter outside the new test's path (the dialog not yet the active
window; the launching control unusable) and are detected by the existing c2b3 tests (1 failure each:
`test_escape_closes_the_dialog_and_returns_the_focus_to_the_launching_control` and
`test_focus_goes_to_the_text_when_the_launching_control_is_no_longer_usable`). The child-process screen tests were not
mutated (the mutation runner patches one process); their assertions were validated by the measurements of section 8.

## 3. Full keyboard flow (test `test_the_complete_keyboard_journey_in_one_session`, PASS offscreen and native)

One window, one project (the A9.3c2b2 synthetic project: 8 coded quotations in 3 documents), key events delivered to the real
widgets. Each step asserts, besides its own result, the request log (`Probe`: every `LoadQuotationContext` submitted, never
more than one outstanding):

1. Open the project, select the code, 8 coded quotations listed; arrow keys through the list ask for **no** context. PASS.
2. **Alt+Enter** on the list: the overview page opens, exactly one request, the text has the focus, text == oracle. PASS.
3. **Shift+Tab** from the text returns to the list without closing the overview. PASS.
4. **Arrow keys with the overview open**: right after each key the overview shows the loading state with an empty body and
   empty headers (no text of the previous quotation), then the exact text of the new one; the focus stays on the list. PASS.
5. **Rapid S -> B -> S -> B -> S with the replies held**: one request outstanding, the late answer for B is discarded and
   shows nothing, the single re-request for S is the only one that is shown. PASS.
6. **Tab** into the text, **Escape**: back to the attributes page, focus on the list, selection kept, no request. PASS.
7. **Volver a atributos** (Space on the button) does the same. PASS.
8. **Tab, Tab, Tab** to **Ampliar contexto**, **Space**: modal dialog; the text has the focus; its text equals the overview's
   and the oracle; **Escape** closes it; the focus is back on **Ampliar contexto**; selection, page and overview unchanged;
   the dialog asked the worker for nothing. PASS.
9. Again: Tab to **Cerrar**, Space closes. PASS.
10. Again: Tab to **Ir a la cita**, Space: the dialog closes first, then the passage is shown through the existing id-based
    navigation: the right document is bound, the right quotation row is current and **Qt's selected highlight text equals
    the quotation's raw text**. PASS.
11. **Enter** on the list (overview open) still goes to the passage and asks for no context. PASS.
12. The keyboard menu of the list (context-menu event) reaches **Ver contexto de la cita**, which opens the overview with
    one request. PASS (synthetic event, see above).
13. **Double-click** on a row still goes to the passage and does not open the overview. PASS.
14. Invariants of the whole run: never more than one request in flight, only `LoadQuotationContext` requests, the project
    file bytes and the folder listing unchanged, no error banner, no dialog left open. PASS.

`test_the_same_journey_with_the_mouse` (PASS offscreen and native) does the selection, the overview, **Ampliar contexto**,
**Cerrar**, **Ir a la cita** (all with `QTest.mouseClick` on the real widgets), a double-click in the overview text (selects
a word, never navigates), a double-click on a row and **Volver a atributos** with the mouse. Native observation behind a
helper: the coded list is only **54 to 58 px high** at 1024 x 576 and 1100 x 572 and 84 px at 1280 x 720, while one row is
**158 px high** (the longest 176), so a row is rarely fully visible; the tests click the visible part of the row. This is the
pre-existing layout of the retrieval panel (A9.2e), not a change of A9.3.

## 4. Context and modal navigation

* Escape / Back / Shift+Tab / Alt+Enter / Enter / double-click / menu: section 3 (also the A9.3c2b2 and c2b3 suites, 145
  tests, PASS natively in section 2b).
* **Modal Escape and Close restore the focus** to **Ampliar contexto** (steps 8 and 9). Two A9.3c2b3 mutants that only matter
  when the launching control is unusable or the dialog is not yet the active window are caught by the existing c2b3 tests
  and not by the new journey (section 2c); they are equivalent in the new test's path, not a gap.
* **Observation (native, reproducible): a key event sent before the dialog is the application's active window is swallowed.**
  `dialog.isActiveWindow()` is already `True` when the dialog is shown (a modal child shares its parent's activation) but
  `QApplication.activeWindow()` is still the main window for a few milliseconds, and `QApplication.focusWidget()` is still a
  widget of the overview. A synthetic Escape sent then is matched by the overview's `WidgetWithChildren` shortcut (which
  `_escape_in_preview` deliberately ignores while the dialog is open) and never reaches the dialog, which stays open. In
  the probe this happened for the first dialog of a process until the probe waited for `QApplication.activeWindow() is
  dialog` (2 polls of 5 ms). The new tests wait for that (`activate()`). **Whether a person pressing a physical key in the
  few milliseconds after the dialog appears can hit this: NOT VERIFIED** (see section 13); the product code is unchanged.
* **Current-revision navigation** works from the overview and from the dialog (step 10); **historical-revision navigation
  stays unavailable** (section 5). **Project close and reopen invalidate old contexts** (section 5).

## 5. Revision and integrity safety

All with real events, offscreen and native, PASS:

* `test_a_historical_quotation_is_read_expanded_but_never_navigated_to`: the overview shows the "Revision anterior" label and
  the explanation, **Ir a la cita** is disabled with the historical hint and skipped by Tab, **Ampliar contexto** is enabled,
  the dialog has no **Ir a la cita** (Tab goes from the text to **Cerrar**), its text equals the oracle, nothing navigates
  and no extra request is made.
* `test_closing_and_reopening_the_project_invalidates_every_old_context`: while the dialog is open the project is closed
  (real worker round trip): the dialog is dismissed without navigation, the overview is empty and the control disabled, the
  attributes page is back; after reopening the same file the generation is higher, the overview is empty, a new Alt+Enter
  shows the loading state with an empty body and then the exact text.
* `test_stored_damage_and_a_stale_reference_are_reported_differently_through_the_real_flow[integrity|stale]`: with the
  stored snapshot of a quotation damaged from outside the application, the overview shows the **integrity** sentence (error
  banner); with the quotation deleted from outside after the list was shown, it shows the **stale-reference** sentence (not
  the integrity one). In both: empty body, no text of the quotation anywhere in the message, **Ampliar contexto** and **Ir a
  la cita** disabled; a healthy quotation of the same project then works.
* Existing and re-run natively: stale sequence / generation / selection / page cases one by one, replies in the worst order,
  fifty rapid selection changes, dismissal of the dialog on seven kinds of context loss (A9.3c2b2 and c2b3 suites).

## 6. Unicode fidelity

`build_matrix` stores a synthetic project through the production application layer: document 1 (long Spanish name, 180
characters with accents) holds, between 648-code-point fillers, a short quotation (11 code points), **300** and **5000** code
points, a **multi-line** one (LF, with a blank line), astral characters (U+1F600, U+10348), **combining marks** (NFD "cafe" +
U+0301, "nin" + U+0303 + "o") next to their **NFC** forms, a **ZWJ family sequence**, **NBSP**, and three quotations whose
boundaries fall **inside** a grapheme cluster (start inside "e + acute", end between "e" and its accent, both ends inside the
ZWJ sequence); document 2 comes from a **CRLF** source (stored with LF, the only canonicalization, asserted) with a 4-line
quotation that contains a blank line; document 3 (6000 CJK ideographs) gives **UNAVAILABLE** sides and **UNDETERMINED** splits.

For each of the 14 quotations (`test_a_stored_context_is_shown_exactly_in_the_overview_and_the_expanded_window`, PASS offscreen
and native): the verified DTO is compared with the **stored text sliced independently** (quotation, and each AVAILABLE side
from its edge); the overview's `toRawText()` equals the established oracle (`expected_raw_text`, LF -> U+2029 and nothing
else) *and* the independently sliced text with LF replaced, and has the same length; **only the quotation** carries the
bold + underline mark and its text equals the stored quotation; the dialog shows the same text and the same three header
sentences as `describe_context`, with the whole long document name. Additional tests: SPLIT / UNAVAILABLE / UNDETERMINED are
what the stored text implies and are said in the overview; NFD stays NFD and NFC stays NFC (NFC of the NFD text differs from
it), NBSP stays NBSP (two of them); 5000 code points scroll in the overview, nothing is truncated and no ellipsis is added.
Current and historical revisions are covered by the A9.3c2b2/c2b3 suites (`old`, `new` quotations). **No normalization or
silent substitution** was observed; two in-memory mutants (an NFC normalization of the inserted text, NBSP replaced by a
space) fail the new tests.

## 7. Main-window geometry (native, 125 %, usable 1536 x 816)

`test_the_overview_and_the_expanded_window_leave_every_main_window_metric_alone[1024x576|1100x520|1280x720]` (PASS offscreen
and native): the complete metric dictionary (`geometry()`: window, minimum and size hints, central hint, text viewport,
right-column width, coded list, both splitters, bottom area and its hint) is **identical** on the attributes page, on the
context page, while the dialog is open and after it. Measured natively (the actual size is read back):

| Requested | Actual window (frame) | Min hint (window / central / bottom) | Text viewport | Coded list | Outer splitter | Inner splitter | Bottom area | Overview buttons (go / back / expand) | Overview body (visible lines of about 28 to 34) |
|---|---|---|---|---|---|---|---|---|---|
| 1024 x 576 | 1024 x 576 (1024 x 606) | 473x572 / 473x520 / 455x110 | 432 x 326 | 256 x 58 | 330, 114 | 274, 448, 274 | 1006 x 114 | 81x28 / 117x28 / 28x28 | 994 x 34 (1) |
| 1100 x 520 | **1100 x 572** (clamped; 1100 x 602) | same | 508 x 326 | 256 x 58 | 330, 110 | 274, 524, 274 | 1082 x 110 | same | 1070 x 30 (1) |
| 1280 x 720 | 1280 x 720 (1280 x 750) | same | 688 x 404 | 256 x 84 | 408, 180 | 274, 704, 274 | 1262 x 180 | same | 1250 x 100 (5) |

* Document viewport, coded list, splitters: unchanged (PASS). No horizontal overflow: the overview body has no horizontal
  scroll bar and every header line and button lies inside the preview at all three sizes; the dialog's labels, reader and
  button lie inside it (PASS). No control clipped (PASS). The overview body **stays scrollable**: 5000 code points need
  23 to 33 scroll steps and PageDown moves it (PASS); at 1024 x 576 and 1100 x 572 it shows **one line** of text at a time
  (110 to 114 px bottom area), the pre-existing A9.3c2b1 compromise (header compaction is a later increment).
* The minimum height of the window is **572 px** at every size: the 1100 x 520 request is clamped to 572 (PASS; the actual
  clamp, not an assumption).
* **G1** (a window shrunk after the project opened grows again; pre-existing, not touched): `test_g1_is_not_changed_...[3 sizes]`
  runs the A7.5 sequence in three arms (no overview; overview used; overview and expanded window used). Native: the window size
  is the same at every step in all three arms (1024 x 576 stays 1024 x 576 and so on) (PASS). Offscreen, whose minimum width
  is larger than 1024, the window is widened at the first layout change, which the overview's page switch is (1024 -> 1158
  wide): that is G1 again; the arms are then identical, and opening and closing the dialog changes nothing (PASS). **G1 itself
  is neither fixed nor worsened.**

## 8. Dialog dimensions against available screen space

**Method.** Resizing the main window does not make the monitor smaller. The dialog sizes itself from
`parent.screen().availableGeometry()` (`context_dialog._usable_area`, `initial_size`) and `_fit_to_screen` keeps its frame
inside that area. Two supported, reliable Qt means give a *real* smaller `QScreen` without touching display settings:

1. **Offscreen, configured screens** (`QT_QPA_PLATFORM=offscreen:configfile=...`, the platform's own JSON; `x`, `y`, `width`,
   `height`, `dpr`, `logicalDpi`): five screens side by side, the main window moved onto each with `QWindow.setScreen`, the
   dialog's `frameGeometry()` compared with that screen's `availableGeometry()` (test
   `test_the_expanded_window_fits_each_smaller_usable_screen_offscreen`, PASS, runs in the default gate).
2. **Native Windows under `QT_SCALE_FACTOR`**: the usable area is divided by the factor, so the real taskbar-reduced work area
   becomes smaller in logical pixels (test `test_the_expanded_window_fits_a_constrained_usable_area_natively`, PASS natively,
   skipped offscreen). Factor 1.5 gave a screen of 1024 x 576 with a **usable area of 1024 x 544** (the work area below the
   taskbar), which is the constrained 1024 x 576 case.

The dialog was opened for a 5000-code-point quotation, a short one with the long document name and the all-UNAVAILABLE
one, with the parent at the default position, at the origin and at the far corner of the screen. In every case the whole
frame was inside the usable area, the labels, reader and buttons inside the dialog, no horizontal scroll bar, PageDown
scrolled, Escape closed it and the focus returned to **Ampliar contexto**.

| Screen (usable) | Platform | Dialog frame (w x h) | Lines visible (5000 / short / CJK) | Result |
|---|---|---|---|---|
| 1536 x 816 (real, 125 %) | native | 900 x 642 | 26 / 26 / 28 | PASS |
| 1024 x 544 (scale 1.5, effective 187.5 %) | native | 716 x 428 | 13 / 13 / 16 | PASS |
| 768 x 408 (scale 2.0, run by hand, not in the gate) | native | 537 x 375 | 10 / 10 / 13 | PASS |
| 640 x 340 (scale 2.4, run by hand, not in the gate) | native | 520 x 319 | 6 / 6 / 8 | PASS |
| 1366 x 768 | offscreen | 904 x 580 | 30 / 30 / 32 | PASS |
| 1024 x 576 | offscreen | 720 x 436 | 17 / 17 / 21 | PASS |
| 1024 x 536 | offscreen | 720 x 406 | 15 / 15 / 19 | PASS |
| 800 x 600 | offscreen | 564 x 454 | 15 / 15 / 21 | PASS |
| 640 x 480 | offscreen | 524 x 364 | 9 / 9 / 15 | PASS |

Offscreen frames use that platform's frame margins (no real title bar) and its wider font; the native rows are the
trustworthy ones for pixel sizes. **Limits, stated plainly:** these are Qt screens, not a smaller physical monitor: the real
taskbar behaviour of a 1024 x 576 monitor, other physical sizes and multi-monitor edges (two displays are attached) were not
tested: **a real small monitor: NOT VERIFIED.** The 900 x 642 measurement of A9.3c2b3 was on a 1536 x 816 usable area and
says nothing about smaller ones by itself; the table above does.

* **No dialog overflow was found, so no correction is proposed.**
* **Finding outside A9.3 (FAIL, pre-existing, not touched):** the **main window itself** does not fit a 1024 x 544 usable
  area. Its minimum height is 572 px (frame about 592 with the title bar), 48 px more than the 544 available; in the scale 1.5
  run its frame was 1024 x 592, at scale 2.0 it was 1280 x 587 in a 768 x 408 area. The minimum hint (473 x 572) is
  unchanged by A9.3 (it is the same in the A9.3c2b1 layout measurements), so this predates and is not caused by the dialog;
  the dialog still fits and is reachable.

## 9. Long-quotation readability

Native, usable 1536 x 816: the dialog is 900 x 642 with a reader viewport of 862 x 458 (850 x 458 with the scroll bar), **26
lines** of text at once (28 with a one-line title). The 300-code-point context is visible **without scrolling**; the
5000-code-point quotation (about 42 lines at that width) scrolls **16 lines** inside the dialog, vertical bar only (the text
wraps, `ScrollBarAlwaysOff` for the horizontal bar); the 180-character document name wraps on two label lines, whole. At 1024
x 544 (scale 1.5): 13 lines, 37 scroll steps for 5000 code points. In the overview at 1280 x 720: 5 visible lines (28 in
total, 23 steps); at 1024 x 576: **1** visible line, which is why **Ampliar contexto** exists. Selection, copy and keyboard
scrolling of the dialog are covered by the c2b3 tests (re-run natively). **Reading comfort for a person (font size, line
length, long sessions): NOT VERIFIED** (no user test).

## 10. Accessibility limitations

* **Screen reader (Narrator, NVDA): NOT VERIFIED.** No assistive technology was run. Accessible names, descriptions and
  tooltips are *set* (checked by tests) but that is not screen-reader compliance, and how Narrator announces the dialog,
  its three wrapped labels or the focus return is unknown.
* **High DPI: NOT VERIFIED.** The machine is at 125 %; the QT_SCALE_FACTOR runs reach an effective 187.5 %, 250 % and 300 %
  for layout only (section 8), but fonts, icons, a real 200 % display, per-monitor scaling and the hand-over between the two
  attached displays were not examined.
* **High-contrast themes and other fonts: NOT VERIFIED.**
* **Physical keyboard: NOT VERIFIED.** All key input in the tests is Qt-synthetic; the physical Menu key, Alt+Enter on a real
  keyboard (including keypad Enter) and the first key after the dialog appears are a manual check (section 13).

## 11. Icon-only control assessment (nothing was changed)

Measured natively on the current **Ampliar contexto** control, and on a throw-away widget for the label question:

* **Keyboard reachability: PASS.** Focus policy includes Tab; reached by Tab from the overview text in 3 presses (go, back,
  expand), or 2 when **Ir a la cita** is disabled (a historical quotation); it is the last Tab stop of the overview; **Space**
  activates it (tested). There is **no shortcut and no menu entry** for it (a deliberate c2b3 decision); the only keyboard
  route is the Tab stop.
* **Focus visibility: PASS (native and offscreen).** Qt paints the focus indicator only after the focus was moved with the
  keyboard (`setFocus` alone painted **0** differing pixels, natively and offscreen: observed), so the test reaches the
  control with real Tab events: **384 of the button's 784 pixels differ** between the focused and the unfocused image (28 x
  28 px at 125 %).
* **Accessible name and tooltip: PASS as properties.** Accessible name "Ampliar contexto", accessible description and tooltip
  "Ampliar contexto: abre el contexto completo de la cita en una ventana de lectura." (disabled: "Disponible cuando se
  muestra el contexto verificado de una cita."). Whether Narrator reads them: NOT VERIFIED.
* **Tooltips are mouse-only.** After moving the focus to the control with Tab and waiting 1.2 s no tooltip is shown
  (`QToolTip.isVisible()` is false), so a keyboard-only sighted person sees only a 16 x 16 px icon with a focus frame.
* **Can an ordinary sighted keyboard user discover its purpose? Assessment (not a user test): poorly.** The icon is Qt's
  `SP_TitleBarMaxButton`, the conventional glyph for *maximize window*, which suggests resizing the main window rather than
  opening a reading window; it has no visible text, no tooltip for the keyboard, no shortcut hint and no menu entry. The
  person finds it only by seeing the square button at the end of the first row or by tabbing through. This is a discoverability
  weakness, not a defect of the dialog.
* **Would a short visible "Ampliar" label fit?** Measurements on a throw-away `ContextPreview` (the real control untouched;
  `test_measurement_of_what_a_short_visible_label_would_cost`, PASS): the button grows from 28 to **81 px** (icon + "Ampliar"),
  the preview's minimum width from **256 to 309 px** natively (438 to 534 offscreen), and the slack over the two labelled
  buttons from **58 to 111 px**, which exceeds the **60 px** allowance asserted by A9.3c2a's
  `test_the_width_is_never_fixed_or_driven_by_the_content` by 51 px (that assertion would have to be revised; it was *not*
  changed, as instructed). The title line at 520 px goes from 264 to 211 px (157 px for "Ampliar contexto") and stayed
  elided with an ellipsis in all three variants natively; offscreen (wider font) the label leaves the title no room at 520 px.
  The **main window needs no change**: its minimum width (473 px native) is above the preview's with the label (309 px), so no
  window, splitter or bottom-area metric moves. The earlier statement (A9.3c2b3) that a label conflicts with the
  long-name ellipsis assertion was not reproduced for the elision itself (only the width allowance conflicts); I measured the
  elision outcome, not that test's whole body. **Decision on the label is the user's (section 13).**

## 12. Intermittent pytest-crash findings (read-only investigation; nothing was changed to hide it)

**Question.** Earlier increments (the A9.3c2b1 and A9.3c2b3 evidence) report that a full `tools\check.py` run once ended with the
pytest process disappearing near `test_ui_a92f_retrieval_details.py` (about 61 %), with no traceback and no failing test; a
rerun then passed.

**Observed in this increment (evidence).**

* The untouched baseline gate (section 1) did **not** crash: pytest completed, 2973 passed.
* `test_ui_a92f_retrieval_details.py` alone, offscreen, `-X faulthandler`, **10 consecutive runs: 10 x (29 passed), exit 0**,
  16.0 to 17.4 s each.
* The whole `tests/ui` folder (offscreen, `-X faulthandler`, large tests included) three complete runs: **806 passed, 1
  skipped, exit 0** (676 s, 519 s, 531 s; these include the new tests except the last one added, the A9.2f beside-the-context
  test). A further run (the third started) was cut short by my own stop of the loop (exit 127, not a crash). Combined and
  isolated execution therefore both passed; the fault **did not reproduce** in 13 further complete pytest processes plus the
  final gate (section 12b). (The loop script survived my stop request and ran its last iteration to the end by itself; I did
  not force-kill it.)
* Windows Event Log (Application, since 2026-11-01): **no** `Application Error` / WER event for `python.exe` on any of the
  days of the earlier incidents (2026-11-12 on the A9.3c2b1 and A9.3c2b3 commits). The log does hold **23** `python.exe`
  faults on 2026-10-29 and 2026-10-30 (15:12 to 18:39), all `Qt6Core.dll` 6.12.0.0 with PE timestamp `0x6ab74edd`, exception
  `0xc0000409` (fail-fast), fault offset `0x1ce68`, from the **Python 3.14.7** installation
  (`...\Programs\Python\Python314\python.exe`), not the repository's 3.15.2 venv; nine `python.exe` dump files from that period exist in
  `%LOCALAPPDATA%\CrashDumps` (not opened). The venv's own `Qt6Core.dll` has the **same build** (PE timestamp `0x6ab74edd`,
  file version 6.12.0.0). So the machine has a history of a deterministic Qt6Core fail-fast with this Qt build, under another
  interpreter and before A9.3; **nothing links it to the A9.3 incidents**, which left no Windows fault record at all (so a
  process terminated from outside, or an exit that Windows does not log as a fault, is not excluded).
* Process exit information available: none for the two earlier incidents (only "pytest stopped"); for the runs above exit
  code 0.
* a92f is the file whose tests open the **real** modal details window with timers (a 50 ms step, an 8 s `_never_hang`
  rejection) and use `QApplication.activeModalWidget()`; `test_ui_a92f` is also where the pytest percentage position of the
  two earlier incidents agrees.

**Hypotheses (not established; each would need its own experiment).**

* H1, a Qt fail-fast (`qFatal` / abort) at an object-lifetime edge (a modal dialog, a timer or the worker thread torn down
  at a test boundary); the 23 old `0xc0000409` events show this class exists on this Qt build here.
* H2, a Windows focus / activation interplay with the real modal windows of a92f (a native run is also where this
  increment found the activation lag of section 4), only in the default (offscreen) gate where there is no activation.
* H3, an exit caused from outside the process (the tool or shell that ran the gate being stopped, a terminal closed, memory
  pressure); it would explain the absence of a WER event and the lack of a traceback, and would not explain two incidents at
  nearly the same test.
* H4, resource exhaustion in a long run (the pytest part is about nine minutes, handles and threads).

**Classification.** Intermittent, **not reproducible in this increment**, cause **unknown**, not fixed and **not claimed
fixed**; no test was altered or retried to avoid it. Because it did not reproduce it is not reported as a reproducible
blocker, but it is **an open risk of the gate**; a narrowly scoped follow-up could (a) run the gate under
`-X faulthandler` and `python -X dev` and keep the exit code and the Event Log entry of the failing run, (b) inspect the old
`0xc0000409` dumps for what is at `Qt6Core+0x1ce68` (a symbol lookup, which needs a debugger outside this project's rules:
no REA/Ghidra in development), (c) check whether the earlier failing runs were started with a foreground time limit.

### 12b. Targeted tests and the final gate

`.venv\Scripts\python.exe -I tools\check.py` on the final tree (new tests, evidence not yet written at that moment; no source or
test file touched afterwards), output kept in full:

| Step | Result |
|---|---|
| source scan, research baseline | PASS |
| ruff format | PASS (259 files already formatted) |
| ruff check | PASS |
| mypy | PASS (196 source files, no issues) |
| import-linter | PASS (**8 contracts kept, 0 broken**) |
| pytest | PASS: **3010 passed, 3 skipped**, 85 large tests deselected there (534.13 s) |
| pytest large | PASS: **85 passed** (490.17 s) |

3010 = 2973 + 37 new tests that run offscreen; the 3 skips are the two symbolic-link-privilege skips of the baseline and the
new **native-only** small-screen test (`reason: native Windows only (ASPICIOQDA_UI_TEST_PLATFORM=windows)`), which passes in
the native run of section 2b. **No pytest process exit occurred in this run either.** Earlier, an interim mypy run found
three `unreachable` / `func-returns-value` findings in the new tests (mypy narrows an earlier `is` check on a property);
they were fixed in the tests before the gate. Targeted runs before the gate: the new modules offscreen (37 passed, 1
skipped) and native (38 passed); the in-memory mutants of section 2c.

Encoding and line endings: the three new test files and this document were checked by **bytes**: ASCII only, LF only, a
final newline. `git diff` (tracked files) is empty: nothing existing was modified; the commit adds exactly four new files.

### 12c. Pre-existing failures found by the native runs (not caused by A9.3, not touched)

1. **`test_ui_a92f_retrieval_details.py::test_geometry_is_unchanged_by_opening_and_closing_the_details` fails natively, 3 of
   3 sizes.** Opening and closing the real details window changes the window's minimum width hint from 473 to **545** px
   natively. It passes offscreen (the default; the module docstring says "offscreen"). It fails identically in exported copies
   of **`a16c113` (A9.2f), `b2ab6df` and `555628c`** (run natively with those trees' own source and tests), so it predates
   the A9.3 layout change; it was never run natively by pytest. Not reported as an A9.3 regression and not fixed here.
   The windows' real geometry change, if it is one, is worth a separate look: a 72 px growth of the minimum width after
   closing a dialog.
2. **`tools\gui_smoke_a92d.py` (native smoke of A9.2d/e/f): 227 of 233 checks pass; 6 fail, all in scenario 17 (A9.2f
   keyboard-only details).** Cause: A9.3c2b2 added **Ver contexto de la cita** as the **first** entry of the coded list's
   menu, and the scenario still presses Down three times and expects the three old entries; it lands on **Filtrar citas** (the
   traceback is the scripted filter dialog having no answer left) instead of the details. The scenario is stale, not the
   product: the details window works natively (26 of the 29 A9.2f pytest tests pass natively, including the real-window
   Escape, Tab to **Cerrar** and focus-return tests, and the new
   `test_the_retrieval_details_remain_reachable_from_the_list_menu_beside_the_context_entry` passes natively). The pytest
   counterpart was updated in A9.3c2b2 with approval. **Proposed minimal fix (not applied, needs your approval because it
   changes an existing check):** in `tools/gui_smoke_a92d.py` line 1511 use four Down presses (context, filter, clear,
   details) and add `messages.VIEW_QUOTATION_CONTEXT` first in the expected list at line 1534.

## 13. Remaining requirements for A9.3d

NOT VERIFIED / open, in the order I would take them:

1. **Manual physical-key check (about five minutes, by you):** with the native app and a synthetic project, press the real
   **Menu** key on the coded list (does the context menu open at the row, and is **Ver contexto de la cita** the first entry?),
   real **Alt+Enter** (and keypad Enter), **Tab** to **Ampliar contexto** and **Enter**, then press **Escape** *immediately* after
   the dialog appears (section 4 observation), then **Cerrar**. Record the result next to this file.
2. **Narrator/NVDA pass** over the overview, the dialog and the focus return; **200 % display** and high-contrast checks.
3. **Decision on the icon-only control:** keep it, give it a short visible label **Ampliar** (requires revising A9.3c2a's 60 px
   width allowance; the main window needs no change; measured costs in section 11) or add a shortcut / menu entry (a menu entry
   changes the A9.2c1 action-list assertion).
4. **Header compaction** of the overview (it shows one text line at 1024 x 576 and 1100 x 572).
5. **Fix or retire the two stale native checks** of section 12c (the smoke scenario 17, after your approval of the two-line
   change; and the native behaviour of the A9.2f geometry test: whether the 473 -> 545 px minimum-width growth is real).
6. **The main window's own minimum height (572 px) does not fit a 1024 x 544 usable area**; a real small monitor was not tested.
7. **The intermittent pytest process exit** (section 12) stays open: keep the exit code, Event Log entry and a
   `-X faulthandler` log of the next occurrence.
8. Still not designed: an exact path from a **historical** range to the viewer, and re-reading the project when the dialog opens
   (the dialog shows the context verified when the overview loaded it, by design).
