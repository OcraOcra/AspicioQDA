# A9.2f evidence: keyboard-accessible retrieval details

Baseline: branch `m1/a9`, HEAD `27a6e01f046662d57bbb73875c3be659aac93b84`, clean tree. Untouched baseline gate:
2503 passed, 2 skipped (environmental), 72 large passed, ruff/mypy/import-linter clean.

## What changed

| File | Change |
|---|---|
| `src/aspicioqda/ui/messages.py` | `RETRIEVAL_DETAILS*` constants, `retrieval_criteria_lines`, `retrieval_details_text`. Existing sentences are reused, not copied. |
| `src/aspicioqda/ui/main_window.py` | `Prompts.show_retrieval_details` / `QtPrompts` implementation, `_RetrievalDetailsDialog`, `action_retrieval_details` in the **Filtros** menu and in the coded-quotations context menu, and `MainWindow.show_retrieval_details` with its text builders. Passive hooks that close open details when the retrieval changes. |
| `tests/ui/test_ui_a92f_retrieval_details.py` | New: 29 focused UI tests. |
| `tools/gui_smoke_a92d.py` | Scenario 17 (keyboard-only details) and the menu-contents check extended by one entry. |
| `tests/ui/conftest.py` | `FakePrompts.show_retrieval_details` and `retrieval_details_shown` (see below). |
| `tests/ui/test_ui_a92c1_retrieval_filter.py` | Two asserts extended (see below). |

### Two explicit changes outside the originally listed test scope

1. **`tests/ui/conftest.py`.** The new `Prompts` method makes `FakePrompts` fail the expanded protocol (mypy) and
   `AttributeError` if triggered. Added only the method and a list that records `(title, text)`. No existing field,
   method or expectation was touched.
2. **`tests/ui/test_ui_a92c1_retrieval_filter.py:229-235`.** The A9.2c1 test asserted that the **Filtros** menu and the
   list's context menu hold *exactly* `[Filtrar, Quitar]`. Adding the required action necessarily changes that list.
   The user approved updating only these two asserts. They now list the same two actions in the same order followed
   by `action_retrieval_details`. Nothing else in that file changed. The matching list in
   `tools/gui_smoke_a92d.py` (the menu-contents check of scenario 1) was extended the same way.

No golden was regenerated. No other existing expectation was modified.

## Behaviour

* **Action**: "Detalles de la recuperación…" is the last entry of the **Filtros** menu and of the coded-quotations list
  context menu (`ActionsContextMenu`, so the keyboard Menu key as well). No new row, button, panel or toolbar entry.
  Enabled whenever a project is open (it reads only).
* **Content** (one read-only window, paragraphs separated by a blank line):
  1. the filter line: the whole summary sentence (`retrieval_filter_summary_tooltip`, exactly the summary label's
     tooltip and accessible name), or "Las citas se muestran sin filtro de citas.";
  2. "Criterios del filtro:" with one line per kind: documents, groups, and one line per attribute (values, including
     "Sin valor"). Names are those of the window's own document, group and attribute lists. A text value is shown whole
     between « ». An id that no list holds is shown as "(nombre no disponible)", never guessed;
  3. the whole counts sentence, verbatim from `coded_counts.text()`. It already contains the direct and
     subcode-only counts, matching codings, the documents in scope and total, and the empty-result and category notes.
* **States**: unfiltered, active filtered (ready), no matching quotations (the counts sentence says so first),
  updating (no counts and no names, which are being read again), failed filtered (the whole failure sentence, no counts),
  unfiltered still loading, unfiltered failed (a new passive flag set only after the panel is cleared), and no code selected.
* **Obsolete data**: the window closes by itself when the retrieval changes under it (any clearing of the panel,
  a new state, a new result). It is never a stale snapshot shown as current.
* **Keyboard**: the text has the focus (arrows/Page Up/Down scroll, Ctrl+A/C), Tab reaches **Cerrar**, Escape or
  Cerrar closes. The main window then re-gives the focus to the control that had it (list or Filtros button).
* **No new data path**: no worker request, no SQL, no recount; no new sequence number. No log record is written.

## Tests (offscreen)

29 new tests: menu placement and order, enabling, the keyboard context-menu path, every state with exact agreement with
the existing complete labels, each kind of criterion and its name, unknown names, long text values, Escape / Tab / Cerrar
focus handling, reading a long text in a tiny window, auto-close on a retrieval change and on project close, no extra
request / no sequence change / byte-identical project files, no log records, navigator-filter independence, and unchanged
geometry (before and after opening and closing, at 1024x576, 1100x520 and 1280x720, with and without a filter).
Offscreen a window that a modal window closed over is not re-activated, so focus restoration is asserted on the window's
own `focusWidget()` after the test moved it elsewhere while the details were open; the real application focus is
verified in the native smoke below.

## Native Windows smoke (`tools/gui_smoke_a92d.py`, platform `windows`)

261 / 261 checks (scenario 17 adds the A9.2f checks). Findings:

* The synthetic `QTest` Menu key does **not** produce a context menu on the native Windows platform (Windows creates
  it from `WM_CONTEXTMENU`, which a synthetic key event does not go through). Scenario 17 therefore tries the key first
  and falls back to the `QContextMenuEvent` with the keyboard reason that the Menu key stands for. This run used the
  fallback (`a92f_menu_key_event`). A physical Menu key press was **not** exercised; that remains a manual check.
* The Filtros button opens its menu with Space and does not block (unlike the list's context menu).
* List path and button path both: popup Down x3 + Return, details open with the focus on the read-only text, Tab reaches
  Cerrar, Escape closes, and the real `QApplication.focusWidget()` is the list / the button again.
* The text equals the oracle-derived expected text for the filtered state (9 of 14, 4 of 6 documents), and the
  empty, failed and unfiltered states read as specified. Geometry before and after is identical, and the request log and
  sequences are unchanged.
* Screenshots (not committed): `36-details-from-list.png`, `37-details-from-button.png`.

A scripted smoke test is not a manual accessibility review and certifies nothing about assistive technology.

## Gate

`.venv\Scripts\python.exe -I tools\check.py` on the final tree (exit 0):

* source scan, research baseline, ruff format, ruff check, mypy (strict, 181 files): pass
* import-linter: 8 contracts kept, 0 broken
* pytest: 2532 passed, 2 skipped (the same 2 environmental skips), 72 deselected (2503 baseline + 29 new)
* pytest large: 72 passed

Not run: the smoke's `--seeded-defect` variants (they inject defects into the older A9.2 guards; nothing in them
touches the details), and any physical-keyboard or screen-reader check.

## Prerequisites for A9.3a

* The details window shows no quotation text and no context; A9.3 context preview can reuse `_RetrievalDetailsDialog`
  only if it keeps the "no research content in logs" rule.
* A physical Menu-key check on Windows (and a screen-reader pass) is still outstanding.
* The details auto-close on any retrieval change; A9.3 must not add retrieval-state hooks that bypass
  `_update_retrieval_summary` / `_clear_coded`, or the open details could go stale.
* Open from earlier stages: ADR-001 highlighting decision, A9 remainder.
