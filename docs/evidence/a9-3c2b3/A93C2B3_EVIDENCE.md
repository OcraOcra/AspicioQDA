# A9.3c2b3 evidence: expanded quotation context reading window

## 1. Verified baseline

* Branch `m1/a9`, HEAD `65b725b1254b16cd09595102e3053e57f1140318`, working tree clean.
* The first untouched `tools\check.py` run **failed in its main pytest step**: the pytest process ended abruptly at about
  61 %, inside `test_ui_a92f_retrieval_details.py`, with no traceback and no failing test (every other step passed:
  source scan, research baseline, ruff format, ruff check, mypy 191 files, import-linter 8 kept, large group 85 passed).
  The same unexplained exit was seen once before (A9.3c2b1). `test_ui_a92f_retrieval_details.py` alone passed (29 passed).
  The complete gate was then run again, untouched, before any repository file was modified:
  **2907 passed, 2 environmental skips, 85 large passed, 8 contracts kept, every step PASS.** The cause of the single
  abrupt exit is unknown and is not claimed to be fixed; it did not recur in the rerun.

## 2. Changed files

| File | Change |
|---|---|
| `src/aspicioqda/ui/context_dialog.py` | **new**: `ContextDialog`, the modal reading window (about 190 lines) |
| `src/aspicioqda/ui/context_preview.py` | `expand_button` + `expand_requested` signal, `set_expand_enabled`, `set_chrome_visible`, `describe_context` / `ContextDescription` (the header sentences moved out of `show_context`, strings unchanged), `show_context(..., can_expand=True)` |
| `src/aspicioqda/ui/main_window.py` | `expand_context`, `_verified_context_shown`, `_sync_expand_control`, `_guard_context_dialog`, `_dismiss_context_dialog`, `_restore_focus_after_dialog`, `_escape_in_preview`; dismissal hooks in `_invalidate_context`, `_request_context`, `_update_actions`, `closeEvent` |
| `tests/ui/test_ui_a93c2b3_expanded_context.py` | **new**: 66 tests |
| `docs/evidence/a9-3c2b3/A93C2B3_EVIDENCE.md` | this file |

`messages.py` was not touched (the new texts live next to the preview's existing ones, as in A9.3c2a). **No existing test
was changed.** No application, storage, worker, SQL, schema, dependency or retrieval code changed.

## 3. Expanded dialog design

`ContextDialog(parent, context, document_name, *, can_navigate)` is a `QDialog` (modal), titled "Ampliar contexto de la
cita". It contains three wrapped labels (document label, range and revision, side and split states), a dialog-owned
`ContextPreview` used only for its text body (its header lines and buttons are hidden with `set_chrome_visible(False)`),
**Ir a la cita** (shown only when exact navigation is permitted) and **Cerrar** (default button). The bottom overview is
never moved, reparented or shared. The three labels come from `describe_context`, the same function that builds the
overview headers, so both say the same thing; here they wrap instead of eliding (a 191-character document name is shown
whole at 900 px).

## 4. How the verified context is reused

The window already holds `_context_shown` (a `_ContextShown`: sequence, generation, the full typed request and the
`QuotationContext`). `expand_context` passes `shown.context` itself to the dialog; the test asserts identity
(`dialog.context is window._context_shown.context`) and equality with `quotation_context`'s result for the stored project.
Opening the dialog issues **no** `LoadQuotationContext` and no other request, reads no SQLite row, recomputes no boundary
and hashes nothing: the test replaces `app.context.quotation_context`, `repo.get_quotation/get_revision/
get_current_revision_seq`, `text.context.context_window` and `hashlib.sha256` with functions that fail, wraps `_submit`, and
compares the project file bytes, the folder listing, the request log, the selection, the bottom page, the preview text and
the complete window geometry before and after. The dialog module imports nothing from storage, session, worker or
commands (checked by a test over its imports).

## 5. Navigation safety

* The control is enabled only while `_verified_context_shown()` returns the context: a successful preview, project open and
  not closing, same project generation, same request sequence, context page visible, and the selection still the very
  quotation **and** full typed anchor (`_context_target() == shown.request`). It is re-evaluated on every
  `_update_actions` (every refresh) and again when the control is activated: a stale activation opens nothing and disables
  the control. A cached result is never reopened.
* **Ir a la cita** (dialog) only sets `wants_navigation` and accepts. After the modal loop has ended
  (`exec()` returned) the window navigates only if the dialog was not dismissed, `_context_shown` is still the same object,
  and the existing `_go_to_context_quotation` revalidates generation, sequence, page, selection, the successful state and
  `_can_go_to_context` (current revision, document listed), then the existing id-based `_navigate`. The test records that no
  dialog is showing when `_navigate` runs.
* A historical revision: the button is not shown, a forced `wants_navigation` is refused, and no offset is ever
  approximated in the current revision.

## 6. Modal lifecycle and invalidation

`MainWindow` keeps `_context_dialog` and the `_ContextShown` it was opened with, only while the modal loop runs.
`_invalidate_context` and `_request_context` dismiss it, `_update_actions` (called by `_refresh`, hence by every submit
and reply, including the generation increment of a lifecycle request) dismisses it when
`_verified_context_shown()` is no longer the object the dialog was opened with, and `closeEvent` dismisses it first.
`dismiss()` clears the dialog's reference to the context, sets `dismissed`, clears `wants_navigation` and rejects it; no
banner or message is produced, nothing navigates, and focus is not restored to anything when the project is gone. A second
activation while the dialog is open is refused. Tests run the dialog's real event loop and, from a timer inside it, change
the selection, bump the generation or sequence, invalidate, leave the page, close the project (real worker round trip),
reload the list, close the main window; every case dismisses the dialog with no navigation and a consistent window.
A guard timer rejects a dialog that would hang.

## 7. Keyboard and focus

* On opening the read-only text has the focus: arrows, Page Up/Down, Ctrl+Home/End scroll, Shift+arrows select, Ctrl+A
  selects the displayed source text and Ctrl+C copies it exactly (tested against the fixture text).
* Tab order: text, **Ir a la cita** (when shown), **Cerrar**. Escape closes. **Cerrar** closes.
* On closing, focus returns to the launching control (**Ampliar contexto**) if it is still visible and enabled; otherwise
  to the overview's text if that page is still showing; otherwise nothing is touched. The selected coded quotation, the
  bottom page and the overview are unchanged.
* **Escape fix found by the tests (offscreen):** the overview's Escape `QShortcut` (WidgetWithChildren) also fired while
  the dialog was open (the dialog was not the active window, so the focused widget was still the launching button) and
  left the context page. `_escape_in_preview` now ignores it while the dialog is open. A mutant that restores the old
  behaviour is detected.
* No new global shortcut and no new menu action: the list's context menu, Enter, double-click and Alt+Enter are unchanged.
  **The control is reachable by Tab (last in the preview) and by mouse; there is deliberately no new shortcut.**

## 8. Exact-text fidelity

The dialog body is the overview's own `ContextPreview.show_context` path: `before + quotation + after` inserted by three
`QTextCursor.insertText` calls, no offsets computed, the `toRawText` oracle (`text_bridge.expected_raw_text`), and
fail-closed on a text Qt cannot hold. Tested equal to the oracle for the eight synthetic-project quotations (current,
historical, NFD + astral + NFC, 300 and 5000 code points, CJK with both sides UNAVAILABLE and both splits UNDETERMINED,
long document name), and for synthetic contexts with a ZWJ family sequence, a combining mark, an astral character, NBSP
(kept as NBSP) and LF (a block separator, nothing else). A lone CR fails closed: the body is empty, the explanation is
shown, no label and no **Ir a la cita**. The quotation is the only bold + underlined fragment (tested on text fragments).

## 9. Native Windows geometry

**The control.** An "Ampliar contexto" *labelled* button was tried first and conflicts with two existing assertions of
`test_ui_a93c2a_context_preview.py` (`test_the_width_is_never_fixed_or_driven_by_the_content`: the preview's minimum width
may exceed its two labelled buttons by at most 60 px; `test_a_long_document_name_is_elided_but_fully_available`: at 520 px
the title must still show an ellipsis). Rather than change those tests, the control is **icon only** (Qt's
`SP_TitleBarMaxButton`), square with the height of the other buttons, in the existing action row, last in the tab order,
with the accessible name "Ampliar contexto" and a tooltip that also says so. Its discoverability is therefore weaker than a
labelled button (see limitations).

Method: a temporary measurement test (not kept) on the A9.3c2b2 synthetic project, native Windows and offscreen.

| Native Windows (125 % display, usable screen 1536x816) | window | min hint | bottom area | overview buttons (go / back / expand, width x height) | overview body |
|---|---|---|---|---|---|
| 1024x576 | 1024x576 | 473x572 | 1006x114 | 81x28 / 117x28 / 28x28 | 994x34 |
| 1100x520 (clamped) | 1100x572 | 473x572 | 1082x110 | 81x28 / 117x28 / 28x28 | 1070x30 |
| 1280x720 | 1280x720 | 473x572 | 1262x180 | 81x28 / 117x28 / 28x28 | 1250x100 |

Window minimum hint (473x572), bottom area and overview body are the same as in A9.3c2b2 (the permanent
`test_the_control_and_the_dialog_change_no_geometry_of_the_main_window` compares the complete geometry dictionary of A9.3c2b1
before, while the control is shown, while the dialog is open and after, at all three sizes, plus after other contexts).
The buttons are not clipped and the title line keeps 750 px at 1024.

## 10. Long-quotation reading results

Dialog at the usable screen of the run (native 1536x816: 900x642, offscreen 800x800: 564x604; never above 90 % of the
usable area, tested for seven screen sizes including 500x300). Native text viewport 862x458 (about 26 lines), vertical
scrolling only (horizontal scroll bar off, text wrapped).

| Quotation | Result (native) |
|---|---|
| 300 code points | whole context visible without scrolling |
| 5000 code points | scrolls inside the dialog (about 15 lines beyond the viewport, 97 offscreen with its larger font) |
| 191-character document name | wrapped on two label lines, complete |

Dialog position stays inside the usable area (tested with the parent hanging off the screen edge). The dialog needs the
screen's work area: a screen smaller than about 420x280 usable pixels would clip it (minimum size is capped at 90 % of the
area; not tested below 500x300).

## 11. Targeted and mutation tests

`tests/ui/test_ui_a93c2b3_expanded_context.py`, 66 tests, offscreen **and** native Windows both 66 passed: control
(placement, names, tab order, no clipping, disabled with no project, empty, loading, failure, stale, historical and CJK
enabled), identity and zero extra reads, overview untouched, exact text for eight stored and four synthetic contexts, bold
and underlined only the quotation, UNAVAILABLE / UNDETERMINED, labels, keyboard, scrolling, Escape, **Cerrar**, focus
restoration and fallback, unchanged Enter / Alt+Enter / menu, navigation closing the dialog first, historical refusal,
revalidation after the dialog (sequence, generation, selection, no context, closing), dismissal on seven kinds of context
loss and on project close and window close, no second dialog, stale activation and cached result, size rules, long
quotations, screen edge, geometry at three sizes, module imports.

**Mutation checks** (temporary source edits; each reverted, and the sources verified byte-identical afterwards): 20 mutants.
Detected: stale sequence accepted (2 tests fail), stale generation (2), selection/anchor identity dropped (1), page
visibility dropped (1, after a test was added: it first **survived**), an accidental extra request on open (5), historical
offered for navigation in the window (1) and in the dialog alone (1, after a test was added: it first survived), guard no-op
(3), invalidation not dismissing (2), no focus restoration (2), Escape always leaving the page (1), navigation although
dismissed (1, after a test: first survived), navigation without revalidation (5), control always enabled (5), dismiss
keeping the context (1, after a test: first survived), size cap ignored (1), second dialog allowed (hang, counted
detected), activation checking nothing (2), go always visible (3). **One mutant survives and is equivalent:** removing the
`_dismiss_context_dialog()` call at the start of `closeEvent` changes nothing observable, because `_refresh()` (called a
line later, with `_closing` already set) dismisses the dialog through the guard; the line is kept as the explicit rule.

## 12. Complete quality gate

`.venv\Scripts\python.exe -I tools\check.py` on the final tree, output kept in full: source scan, research baseline, ruff
format, ruff check, mypy (193 source files) and import-linter (**8 contracts kept, 0 broken**) PASS; pytest **2973 passed,
2 environmental skips** (2907 + 66 new), 85 large tests deselected there; the large group **85 passed**.

An earlier run of the final tree failed in mypy only (two "unreachable" findings in a test added late); the test was fixed
and the complete gate re-run, which is the run above. Only this markdown section was written after that run; no source or
test file was touched after it. Existing tests changed: none. ASCII-only and LF endings checked by bytes on every changed
and new file.

## 13. Remaining accessibility and UX limitations

* **No screen reader was used.** Accessible names and descriptions are set (control, dialog, labels, body, buttons) but
  Narrator/NVDA behaviour is unverified; the dialog's opening is not announced by anything beyond Qt's standard dialog.
* Display scaling other than the 125 % of the test machine, other fonts and high-contrast themes were not tried; the
  control's square size follows the other buttons' height but has not been seen at 200 %.
* **The control is icon-only.** It has a tooltip and an accessible name but no visible text; a labelled button would need
  two existing preview-width assertions to change (see section 9) and is the user's call. A keyboard user reaches it as
  the last Tab stop of the preview; there is no shortcut and no list-menu entry (a menu entry would change the A9.2c1
  action-list assertion).
* The overview still shows its three header rows and about one body line at 110 px (header compaction is a separate
  increment).
* The expanded dialog shows the context the window verified when the preview was loaded; like **Ir a la cita**, it does not
  re-read the project when opened (a revision added by an external tool after loading would not be noticed until the
  preview is reloaded). This is the existing A9.3c2b2 behaviour, not a new gap.
* The first untouched gate run had an unexplained abrupt pytest exit (section 1).

## 14. Remaining before A9.3c3 and A9.3d

* A9.3c3 / A9.3d are not designed here. Their prerequisites from this stage: decide whether the control should be labelled
  (approving the two a2 assertions) or reachable from the list menu / a shortcut; manual Narrator and high-DPI checks;
  header compaction of the overview; an exact historical-revision navigation path remains a separate decision.
