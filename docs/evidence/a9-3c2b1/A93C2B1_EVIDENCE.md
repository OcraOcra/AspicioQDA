# A9.3c2b1 evidence: bottom context-preview layout integration

Branch `m1/a9`, built on `b2ab6df8bf64d716a3996819e0e8a66e2d434b60` (A9.3c2a). Scope: layout, page switching,
component ownership and geometry only. The existing `ContextPreview` widget now lives in a `QStackedWidget` in the
bottom slot of the main window's vertical splitter, next to the unchanged attribute panel. No retrieval, selection
handler, worker request, application, storage, schema, dependency, ADR, `messages`, shortcut or user-facing control
was added. The preview is not wired to any data and is not reachable by the user in this increment.

## 1. Verified baseline

* Branch `m1/a9`, HEAD `b2ab6df8bf64d716a3996819e0e8a66e2d434b60`, clean working tree, checked before anything else.
* `.venv\Scripts\python.exe -I tools\check.py` on the untouched committed tree, run to the end before any repository
  file was modified: source scan, research baseline, ruff format, ruff check, mypy, import-linter (8 kept, 0 broken)
  PASS; pytest 2794 passed, 2 environmental skips; large group 85 passed.
* The A9.3c2a evidence was edited after its own final gate; this run validated the exact committed tree.

## 2. Exact layout structure

```text
central QWidget (QVBoxLayout: header row, banner, rows)
  rows: QSplitter(Vertical)            setChildrenCollapsible(False), stretch 1 / 0, setSizes([10000, 180])
    index 0: QSplitter(Horizontal)     navigator | text_view | right column     (unchanged)
    index 1: QStackedWidget "bottomStack"                                       (was: the attribute panel)
      page 0: attribute panel "attributePanel"   setMinimumHeight(110), unchanged, the default page
      page 1: ContextPreview "contextPreview"    empty state, unchanged widget
```

* The stack takes exactly the splitter slot the attribute panel had (index 1, same stretch factor, same `setSizes`).
  The splitter configuration lines are not touched; only the widget added at index 1 changed.
* The attribute panel is built by the same method as before and is still `window.attribute_panel`; its parent is now the
  stack. The stack sets no size, minimum, maximum or size policy of its own.
* `_show_attributes_page()` and `_show_context_page()` are the only switching methods (internal, underscore-named). The
  user-facing control, keyboard shortcuts and request lifecycle belong to A9.3c2b2.
* Wiring: `back_to_attributes_requested` is connected to the attributes page. `go_to_quotation_requested` is **not**
  connected, and the button stays disabled in the empty state ("Ir a la cita" cannot navigate in this increment).

## 3. Component ownership and lifecycle

* `MainWindow` owns one `ContextPreview` (`context_preview`) and the stack (`bottom_stack`), created once in
  `__init__`. No second preview, no top-level window, no session, no worker request, no second SQLite connection, no
  `_context_seq`, no coalescing.
* Default: the attribute panel is shown, before and after a project is opened. The preview starts empty.
* Switching pages changes only which page is visible. It changes no document, coding or attribute selection and writes
  nothing to the project (test: the project file and its side files are byte-identical, and the names under its backup
  folder unchanged). The selected page and the splitter sizes are session state only.
* Project close (`_project_closed`): `context_preview.show_empty()` and return to the attribute page, next to the other
  per-project clears. A project can only be opened while closed, so reopening starts from that default. Generation
  invalidation is unaffected (`_generation` unchanged by switching; the preview holds no request).
* Focus: when the focused widget sits on the page being hidden, focus moves to a visible, enabled control of the page
  being shown (the attributes table when returning, "Volver a atributos" when entering the preview). A focus outside
  the stack (for example the document text) is never moved. Without this, Qt picks the next widget in its focus chain.

## 4. Geometry: before and after

Method: a read-only script (kept outside the repository) opened a real `MainWindow` on a synthetic project (two
documents, a code with five quotations, attributes), selected the long document, a code and a coded quotation, and
recorded the metrics below before the change (the committed tree) and after it, offscreen (Sans Serif 9) and native
Windows (`ASPICIOQDA_UI_TEST_PLATFORM=windows`, Segoe UI 10), with the project closed and open, and (after) with the
context page shown and back on attributes. Existing tools (`tools\gui_geometry_a92d.py`) were not modified or run.
Requested size 1100x520 is clamped by the window's own minimum height; the actual size is recorded, never assumed.

Result: **every one of the following is identical before and after, on both platforms, at all three sizes, with the
project closed and open, and identical on the context page and after returning**: window width and height, window
minimum-size hint, window preferred size, central widget minimum hint, document viewport width and height,
right-column width, coded-retrieval list width and height, outer and inner splitter sizes, bottom area geometry.

| Native Windows | window (open) | window min hint | viewport | right col | coded list | outer splitter | bottom area | preview body |
|---|---|---|---|---|---|---|---|---|
| 1024x576 | 1024x576 | 473x572 | 432x326 | 274 | 256x58 | 330 / 114 | 1006x114 | 34 px |
| 1100x520 | 1100x572 | 473x572 | 508x326 | 274 | 256x58 | 330 / 110 | 1082x110 | 30 px |
| 1280x720 | 1280x720 | 473x572 | 688x404 | 274 | 256x84 | 408 / 180 | 1262x180 | 100 px |

| Offscreen | window (open) | window min hint | viewport | right col | coded list | outer splitter | bottom area | preview body |
|---|---|---|---|---|---|---|---|---|
| 1024x576 | 1434x576 | 920x569 | 844x333 | 274 | 256x65 | 335 / 117 | 1416x117 | 55 px |
| 1100x520 | 1434x571 | 920x569 | 844x333 | 274 | 256x65 | 335 / 112 | 1416x112 | 50 px |
| 1280x720 | 1434x720 | 920x569 | 844x414 | 274 | 256x92 | 416 / 180 | 1416x180 | 118 px |

* The only metric that differs is the bottom widget's raw `minimumSizeHint().height()`: 113 before and 110 after
  offscreen, 109 before and 110 after on native. It is the stack's hint, which honours the attribute panel's explicit
  110 px minimum (`setMinimumHeight(110)`, the value the splitter always used). The effective minimum the splitter and
  window use is 110 before and after (the splitter cannot be dragged under 110, tested), and the window's minimum hint
  is unchanged. The stack's minimum is the maximum over both pages, hidden one included: 110 (panel) against 108 native
  / 90 offscreen (preview), so the preview never raises it. Its minimum width (panel 455 native / 902 offscreen) is
  likewise the panel's.
* The window growing to 1434 px wide when a project opens offscreen is the pre-existing offscreen behaviour (the
  navigator, text and right-column minimums); it is identical before and after and is not caused by the stack. Native
  windows did not grow in this measurement. No resize of the window happens during any page switch (resize spy, 0).
* Dragging the splitter to 110, 180 and other allocations and switching pages leaves every metric above unchanged; the
  user's allocation is never reset.
* Preview inside the real splitter: all six children lie inside the page at 110 and 180 px, both buttons keep their
  minimum hint size (native 81x28 and 117x28), no horizontal scroll bar appears, the attribute tables show none either.

## 5. Native Windows observations and the 110-pixel limitation

* **The preview's text body is approximately one visible line at the 110 px minimum on native Windows (30 px high;
  34 px at 114 px; 100 px at 180 px).** The three header lines and the button row leave about 30 px for text, so a
  quotation with its context scrolls inside that one line. This is a **usability limitation**, recorded as measured.
  It is not evidence that the final preview UX is acceptable, and the preview must not be described as fully usable
  until integrated native testing with real data demonstrates it (A9.3c2b2 or later). The layout was not redesigned
  in this increment (no hiding, overlap or inaccessible control was used to make it fit).
* 108 px (preview minimum) against 110 px (area minimum) leaves 2 px of slack; a larger font or display scaling can
  exceed the area's floor. The attribute panel has the same dependence. Not measured here at other scaling factors.
* No window grew, shrank or moved because of the stack (native: no growth at all).

## 6. Accessibility limitations

* The focus handling in section 3 is tested with the window active (offscreen and native). Screen-reader behaviour
  when the pages change was not verified; no accessible announcement is made on a page change, and no accessible
  description of the stack was added.
* The page cannot be reached by a user yet (no control, no shortcut), so tab order into the preview from the rest of
  the window was not exercised beyond the focus moves above.
* The text body's accessible names and tab order are those verified in A9.3c2a and are unchanged.

## 7. Tests

`tests/ui/test_ui_a93c2b1_context_stack.py`, 34 tests (synthetic project, existing UI fixtures; offscreen and native
Windows both 34 passed, no skips): default attributes page; page 0 is the attribute panel and page 1 the preview;
the stack is index 1 of the existing vertical splitter (the first, outer one) with its stretch and non-collapsible
setting; one preview, no new top-level window; attribute contents, tool buttons, row counts, selections and hints
unchanged through a round trip; switching to the empty preview and back by the real button, by its signal and by the
keyboard; repeated same-page switches; no worker request, no navigation (disabled button click, the unconnected go
signal emitted), no `_context_seq`, `_generation` and pending requests unchanged, project file bytes unchanged;
signal connections (back connected, go not); project close from the preview page (page, state, tables cleared) and
reopen in the same window; close from the attribute page; project file unchanged by switching, splitter drags and
closing; document selection, coded retrieval list, include-subcodes, counts, cursor, scroll and banner unchanged at
three sizes; geometry identical on both pages and after three round trips with zero window resizes; the stack asks
for no more than the panel (minimum height 110, width equal to the panel's, no bound of its own) and the splitter
still stops at 110; the user's splitter allocation preserved over four allocations; no overflow or clipped control at
110 px, 180 px and a large allocation; viewport, coded list, right column and window unchanged; focus moves in both
directions, focus outside the stack not moved; tab order guards.

Mutation checks (temporary, reverted, source verified byte-identical afterwards): no reset on close fails 1 test; no
focus handling fails 1; a stack minimum height of 160 fails 3; "Ir a la cita" connected to navigation fails 2.

### Existing test adjusted (narrow, authorized)

`tests/ui/test_ui_a7_geometry.py:204`, in
`test_dragging_the_attribute_panel_splitter_changes_neither_the_width_nor_the_visibility_of_a_late_target`:

```text
-    splitter = window.attribute_panel.parentWidget()
+    splitter = window.bottom_stack.parentWidget()
```

The assumption "the attribute panel's parent is the splitter" no longer holds by design (its parent is the stack, which
is now the splitter's child). Only this lookup changed, with the user's approval of that exact line: the
`isinstance(splitter, QSplitter)` assertion, the four drag sizes, the width and viewport expectations and
every other line are unchanged, so the test still drags the same splitter slot and checks the same A7 behaviour. The new
tests independently pin that the attribute panel is page 0 of `bottom_stack` and that `bottom_stack` is index 1 of
the splitter. No existing test was weakened, skipped or deleted. Before the change the whole `tests/ui` group had
580 passed and exactly these 2 parametrized cases failing; after it, the affected file and the new file give 42 passed
on both offscreen and native.

## 8. Final gate

`.venv\Scripts\python.exe -I tools\check.py` on the final tree: source scan, research baseline, ruff format
(251 files), ruff check, mypy (190 source files) and import-linter (**8 contracts kept, 0 broken**) PASS; pytest 2828
passed, 2 environmental skips (2794 + 34 new); large group 85 passed.

* Incident (reported, not hidden): the first full run of the final tree ended in `FAIL pytest`. Its pytest stage
  stopped in the middle of `tests\ui\test_ui_a92f_retrieval_details.py` (27 of 29 dots) with no summary line, no
  failure and no traceback, which looks like the pytest process ending abruptly; the large group of that run passed.
  The cause was not identified. That file alone passed (29) at once, and the same pytest stage re-run with
  `-X faulthandler` passed in full (2828 passed, 2 skipped, exit 0). The whole gate was then run again from the start
  and is the run reported above. An intermittent process end of the Windows Qt test run cannot be ruled out; it did
  not recur in two further complete pytest runs.
* This section was filled in after the final run; only this markdown text changed afterwards (the source and test
  files were not touched after the run, and the same files passed the run).

## 9. Requirements for A9.3c2b2

* Decide the preview's usable height before wiring data: the measured approximately-one-line body at 110 px is a
  usability limitation, so choose (with the user) how the context page obtains more height (for example a taller
  splitter default or a documented minimum for that page) without raising the minimum usable window size, then
  re-measure natively with real quotation text.
* Add the user-facing control and its keyboard route to `_show_context_page` / `_show_attributes_page`; call
  `focus_text()` from the user action that opens the page; keep the focus rule of section 3.
* `_context_seq` with strict latest-request-wins, selection identity (`reply.request` against the current selection),
  generation and project-close invalidation, `show_loading()` on submit, `show_empty()` on selection clear and on
  stack switch away, content-free failure sentences from `ErrorInfo.integrity`, the `LoadQuotationContext` busy label.
* `can_navigate` from the displayed revision and the connection of `go_to_quotation_requested` to the existing
  navigation; the document name for the header.
* Repeat the native geometry comparison of section 4 once the preview carries data (long names, long text).
