# A9.3c2b2 evidence: live context preview, freshness and keyboard navigation

Branch `m1/a9`, built on `555628c` (A9.3c2b1). Scope: connect the existing bottom `ContextPreview` to the selection of the
coded quotations and to the existing `LoadQuotationContext` worker request, with strict freshness, single-flight request
coalescing, safe errors, navigation and keyboard access. **Expanded context reading (the modal "Ampliar contexto"
surface) is NOT implemented**; neither is any header compaction. Both belong to A9.3c2b3.

## 1. Baseline and changed files

* Branch `m1/a9`, HEAD `555628c`, clean tree, checked first. `.venv\Scripts\python.exe -I tools\check.py` on the
  untouched committed tree, run to the end before any repository file was edited: source scan, research baseline, ruff
  format, ruff check, mypy, import-linter (8 contracts kept) and the pytest groups all PASS (this validates the committed
  A9.3c2b1 tree, whose evidence was edited after its last gate).
* Production: `src/aspicioqda/ui/main_window.py`, `src/aspicioqda/ui/messages.py`. Nothing else in `src` (no
  `context_preview.py`, `worker.py`, application, storage, schema, dependency or ADR change).
* New: `tests/ui/test_ui_a93c2b2_live_context.py` (79 tests), this document.
* Existing tests changed, each with the user's explicit approval of that exact change (see section 10):
  `tests/ui/test_ui_a92c1_retrieval_filter.py`, `tests/ui/test_ui_a92f_retrieval_details.py`,
  `tests/ui/test_ui_a93c2b1_context_stack.py`.

## 2. Action and shortcut

* `action_view_context` "Ver contexto de la cita" is the **first** entry of the coded list's own context menu (an
  `ActionsContextMenu`, so also the keyboard Menu key). It is enabled exactly when a valid coded quotation is selected in
  an open project (`_context_target()` is not `None`).
* Shortcuts `Alt+Return` and `Alt+Enter` (keypad) with `ShortcutContext.WidgetShortcut`: active only while the coded
  list has the focus. Tests: it is on no other widget's actions, no other action carries those sequences, and Alt+Enter on
  the documents list, the codes tree, the document's quotations, the text and the include-subcodes box (and in the
  preview itself) does nothing and asks for nothing.
* Enter and double-click are untouched (`itemActivated` -> navigation): tests drive both, with the preview closed and
  open; the preview does not open and no context request is made.
* `view_quotation_context()`: returns at once without a valid selection or open project (no request, no page change);
  otherwise records the list as the origin, calls the existing `_show_context_page()`, requests the context and gives the
  focus to the preview's read-only text. The selection is never changed. Repeated activation reuses the same page (one
  `ContextPreview`, two stack pages, no new top-level widget). Switching pages alone issues no request (tested).
* The user-facing text is `messages.VIEW_QUOTATION_CONTEXT`.

## 3. Request scheduling and coalescing

State, all on the main window, session only: `_context_seq` (monotonic token), `_context_wanted` (at most one
replaceable `_ContextWanted(seq, generation, request)`), `_context_shown` (the verified context on screen),
`_context_origin`.

* **One outstanding request.** `_context_in_flight` is read from `_pending` itself (any `LoadQuotationContext` entry), not
  from a separate flag. A reply, applied *or discarded* (other generation, closing), leaves `_pending` before any
  handler, so a discarded reply cannot leave the slot occupied; there is no flag to get stuck.
* **One replaceable wish.** Every selection change, activation and retrieval refresh calls `_request_context()`: a new
  sequence number, `show_loading()` at once (never the previous quotation's text under the new selection), and the wish
  replaces the earlier one. `_pump_context()` submits it only if nothing is outstanding and it is still current; it is
  called after **every** reply (end of `_on_reply`), so the newest wish goes out as soon as the slot is free. A lifecycle
  request in `_pending` (close/open) holds the pump back.
* **A -> B -> A** gets three sequence numbers although the quotation repeats: the first A reply is obsolete (sequence)
  and a second request for A goes out. Tested: two requests in total, never B on screen.
* **Fifty rapid changes**: one request, one replaced wish, exactly one more request after the obsolete reply; at no time
  more than one `LoadQuotationContext` in `_pending` (`Probe.max_in_flight == 1`).
* No new thread, timer, connection or executor; `Reply.request_id` and `Reply.request` of the existing transport are the
  identity (the request object captured at submission is the very object echoed in `Reply.request`).

## 4. Full reply identity and freshness

`_context_is_current(seq, generation, request)`, used by the success and the error handler, requires all of:
not closing; project open; `generation == _generation`; `seq == _context_seq`; the context page visible; and
`_context_target() == request`, i.e. the selected quotation and its full typed `CpRange` (revision id, text hash, start,
end) still equal the request. A reply must also be a `QuotationContext` of the requested quotation id, anchor and of the
document the list shows, otherwise it is refused as `CONTEXT_MISMATCH` and never displayed. A stale success changes
nothing; a stale error changes nothing (no banner, no failure state). Each condition is tested on its own by calling the
handler with exactly one altered input or state (sequence, generation, page, closing, project, other quotation, other
anchor end, other anchor hash), plus a positive control.

## 5. Project close and retrieval invalidation

* `_show_attributes_page()` (also the project-close path) and `_leave_context_page()` call `_invalidate_context()`
  (sequence advanced, wish and shown context dropped, empty preview), so replies still on their way are ignored.
* `_clear_coded()` invalidates the context (it blocks the list's signals, so no selection signal would). `_coded_loaded` and
  `_filtered_loaded` call `_refresh_context()` once their state is committed, because `_fill_coded` restores the selection
  with signals blocked: the context is requested again (exactly once, tested) or, when the quotation left the list, the
  empty state is shown. Covered: code change, include-subcodes, retrieval filter apply/clear, a metadata change that
  refreshes the retrieval, a coding refresh that keeps the selection, a refresh that removes the selected quotation.
* Project close with a request outstanding (real worker) and with the close reply delivered *before* the context reply
  (held replies): empty preview, attribute page, banner "Proyecto cerrado.", the late reply logged `discarded`, no stuck
  slot; reopening (new generation, also a different project) shows only the new project's text.
* The A9.2f details window still closes itself when the retrieval changes while the context page is open; the A7.6
  navigator filter is neither read nor written.

## 6. Error presentation

`messages.context_error_text(error, reason)` (and `BUSY["LoadQuotationContext"] = "Cargando el contexto..."`, kept within
the width the existing A7 test allows for read labels). `ErrorInfo.integrity` is the only thing that selects the damage
wording, because the codes overlap (same `REVISION_MISMATCH`/`text_sha256` for a stale request and a damaged project; a
test pins that both texts differ). Integrity failure: banner `error`, preview in the failure state with an empty body, no
context text, no "recovery" claim. Ordinary `REFERENCE_NOT_FOUND` / `REVISION_MISMATCH`: "la cita ya no existe o
cambio ...", banner `refusal`, never worded as corruption. Internal: the usual internal-error sentence. Texts hold the
stable code only, never research text (tested against every test phrase). A real stored-damage case (snapshot altered
from outside while the window holds the project) reports `SNAPSHOT_MISMATCH` as integrity and a healthy quotation of the
same project still works afterwards.

## 7. Keyboard flow and focus return

* Opening focuses the preview text. Escape (a `QShortcut` with `WidgetWithChildrenShortcut` on the preview only) and
  **Volver a atributos** call `_leave_context_page()`: back to the attributes page, focus to the originating coded list
  with the selection untouched, no navigation, project file unchanged (tested). Escape on the list itself does nothing.
  Tested from the text, from "Ir a la cita" and from "Volver a atributos", and with the button.
* If the origin list is disabled or the page was opened without an origin (the b1 internal switch), the focus goes to the
  attributes table, a visible enabled control. Closing the project from the preview leaves the focus on a visible control.
* **Qt focus chain (inspected, not assumed).** In the window the preview's buttons were ahead of its text
  (Tab from the text went straight to the author box; Shift+Tab went to the buttons first), because the order set inside
  the widget is lost when it joins the window. Smallest local fix, in `main_window.py` after `setCentralWidget`: two
  `QWidget.setTabOrder` calls (text, "Ir a la cita", "Volver a atributos"). Result, tested: **Shift+Tab from the text goes
  directly to the coded list with the preview still open**, arrow keys then update the context and the focus stays on the
  list, Tab returns into the text, Tab inside the preview is text -> go -> back -> out. A historical context skips the
  disabled go button. No new shortcut was needed; an F6-style pane key was considered and **not** added.
* Focus assertions use `window.focusWidget()` (the application's `focusWidget()` is `None` whenever the OS has not
  activated the window; native Windows did so intermittently in early runs of this test file, which is why the helpers
  re-activate the window and the assertions use the window's own focus widget; 5 consecutive native runs of the file passed after that).

## 8. Navigation safety

`can_navigate` is true only for a quotation of the **current** revision whose document is listed
(`_can_go_to_context`); the preview additionally forces the button off for a historical revision. `go_to_quotation_requested`
is connected to `_go_to_context_quotation`, which revalidates generation, sequence, page, the selection and the quotation
identity (`_context_target() == shown.request`), the successful state and current-revision eligibility, then calls the
existing id-based `_navigate`. Historical quotations are non-navigable: button disabled and a direct call refused; no
offset is approximated. Tests: a current navigation selects the document and quotation by id while the preview stays; each
revalidation failure (sequence, generation, selection that differs *only* by selection without any signal, no verified
context) refuses.

## 9. Native geometry and realistic-length text

Method: a temporary measurement test (not in the repository) opened a real `MainWindow` on the synthetic project (three
documents, a document name of 191 characters, quotations of 22, 300 and 5000 code points, an NFD/astral/NFC quotation, a
CJK document with both sides UNAVAILABLE, a historical-revision quotation), native Windows
(`ASPICIOQDA_UI_TEST_PLATFORM=windows`) and offscreen, after showing the longest existing busy label at the size.
The headers and splitter were not changed. **Every** metric (window, minimum hint, document viewport, coded list, outer
and inner splitter, bottom area) was identical on the attribute page and with each of the five contexts shown, and after
Escape, at all three sizes (the same is a permanent test, `test_showing_a_live_context_changes_no_geometry_of_the_window`).

| Native Windows | window | min hint | viewport | coded list | outer splitter | bottom | preview body |
|---|---|---|---|---|---|---|---|
| 1024x576 | 1024x576 | 473x572 | 432x326 | 256x58 | 330 / 114 | 1006x114 | 994x34 |
| 1100x520 | 1100x572 | 473x572 | 508x326 | 256x58 | 330 / 110 | 1082x110 | 1070x30 |
| 1280x720 | 1280x720 | 473x572 | 688x404 | 256x84 | 408 / 180 | 1262x180 | 1250x100 |

* The requested 1100x520 is clamped by the window's own minimum height of 572, as before.
* **The preview body is still approximately one visible line at the 110 px bottom height (30 px; 34 px at 114 px; 100 px,
  about five lines, at 180 px).** A 300 or 5000 code-point quotation therefore scrolls inside roughly one line at the
  smallest sizes. This is a recorded usability limitation; **the complete reading experience is NOT accepted at that
  size.** Headers, chrome, minimum window size and splitter were not touched; the larger reading surface is A9.3c2b3.
* Focus natively: opening from the list puts the focus on the preview text; Escape returns it to the coded list with the
  selection kept; Shift+Tab from the text reaches the coded list with the preview open (all three sizes).
* Offscreen only (pre-existing, same as A9.3c2b1): the window can grow when a busy label is shown at a small size. It
  does this for any read request; the permanent geometry test therefore compares two states that have both shown the longest
  existing label. Native windows did not grow.

## 10. Tests and adversarial results

`tests/ui/test_ui_a93c2b2_live_context.py`, 79 tests (offscreen and native Windows both pass): action, menu and shortcut
scope; Enter and double-click; closed project and no selection; current, historical, Unicode (NFD, astral), 300 and 5000
code-point, UNAVAILABLE and UNDETERMINED contexts, each equal to what `quotation_context` returns for the stored project;
missing document name; A -> B -> A; fifty changes; one outstanding plus one wish; worst-order, replayed and stale
success and error replies (five error kinds); every freshness condition singly; mismatching reply; ordinary, integrity,
internal and real stored-damage failures; selection, code, include-subcodes, filter, metadata, blocked-signal refresh,
removal; details window; close with a request outstanding, close reply before context reply, reopen (same and another
project); focus return, scoping, unusable origin, Shift+Tab path, tab order, historical skip; navigation; no write
(project bytes and folder listing identical); no research text in logs, request log, banner; busy label; geometry.

**Mutation checks** (temporary source edits, each reverted; the sources were verified byte-identical afterwards; run with
`--maxfail=3`): 16 mutants, all detected. Dropped sequence check (2 tests fail), generation (1), page visibility (1),
selection/anchor identity (1), accidental second outstanding request (3), stale error not ignored (3), no re-request after a
blocked-signal refresh (2), `_clear_coded` not invalidating (2), integrity flag ignored (2), historical offered for
navigation (1), return ignoring the origin (2), selection changes not refreshing (3), wish queue instead of replacement (3),
pump not run after a reply (3). Two mutants first **survived** (go not revalidating the selection; leaving the page not
invalidating) because other checks covered them; one test each was added and both are now detected.

### Existing tests changed (each approved by the user for exactly this change)

* `test_ui_a92c1_retrieval_filter.py` (the list's expected actions): `w.action_view_context` added as the first element.
* `test_ui_a92f_retrieval_details.py` (keyboard menu test): one more `Key_Down`, because with a selected row (focusing the
  list selects the first) the first enabled entry is now "Ver contexto de la cita"; comment updated.
* `test_ui_a93c2b1_context_stack.py`: the clause asserting `_context_seq` is absent was removed; the test asserting the go
  signal is *not* connected was renamed and now asserts both signals are connected. These pinned "not wired yet".
* Not changed: the A7 busy-label width test (the new label is short enough), every other existing test.

## 11. Final gate

`.venv\Scripts\python.exe -I tools\check.py` on the final tree (all stages, output kept in full): source scan, research
baseline, ruff format, ruff check, mypy (191 source files) and import-linter (**8 contracts kept, 0 broken**) PASS; pytest
**2907 passed, 2 environmental skips** (2828 + 79 new), 85 large tests deselected there; the large group **85 passed**.
This section was filled in after the run; only this markdown text changed afterwards (source and test files were not
touched after the run).

## 12. Remaining for A9.3c2b3 (not implemented here)

* **Expanded context reading is NOT implemented**: the modal "Ampliar contexto" window, with real room for 300 and 5000
  code-point quotations, is A9.3c2b3. The bottom preview is an overview and is about one line high at 110 px.
* Header compaction is deferred; the headers still take three rows above the text.
* Native checks with other display scalings and fonts, and with a screen reader (the page change announces nothing and the
  preview body's accessible names are those of A9.3c2a), were not done.
* After a non-integrity stale-reference error the list is not refreshed automatically; the message asks the person to
  select again or refresh.
* A historical quotation can be previewed but not navigated to; an exact historical-navigation path would be a separate
  decision.
