# A9.3c2a evidence: isolated quotation context preview widget

Branch `m1/a9`, built on `9189db91b4b12dad5ed627ea5c024bff652e9c37` (A9.3c1). Scope: one new, isolated, read-only Qt
widget (`src/aspicioqda/ui/context_preview.py`), its tests and this document. Nothing uses the widget yet. No
`main_window.py`, `QStackedWidget`, splitter, Atributos panel, worker, application, storage, `messages`, schema,
migration, dependency, ADR or existing-test change.

## 1. Verified baseline

* Branch `m1/a9`, HEAD `9189db91b4b12dad5ed627ea5c024bff652e9c37`, clean working tree.
* `.venv\Scripts\python.exe -I tools\check.py` on the untouched tree: source scan, research baseline, ruff format,
  ruff check, mypy, import-linter (8 kept, 0 broken) PASS; pytest 2716 passed, 2 environmental skips (symbolic-link
  privilege); large group 85 passed.
* Process note (reported, not hidden): the first baseline run was started and, while it was still running, the new
  widget file was written into `src/`. That run was therefore no longer a clean baseline. It was stopped, the file was
  moved out of the repository (working tree verified clean), and the full gate was run again from the start. The result
  above is from that second, uninterrupted run. The tests were drafted outside the repository until it passed.

## 2. Public interface

```text
class ContextPreviewState(Enum): EMPTY, LOADING, CONTEXT, FAILURE

class ContextPreview(QWidget):
    go_to_quotation_requested: Signal()          # "Ir a la cita" clicked (button enabled only when permitted)
    back_to_attributes_requested: Signal()       # "Volver a atributos" clicked (enabled in every state)

    state -> ContextPreviewState
    show_empty() / show_loading() / show_failure(text: str)
    show_context(context: QuotationContext, document_name: str, *, can_navigate: bool)
    navigation_enabled -> bool
    source_text() -> str      # toRawText() of the displayed context, "" unless state is CONTEXT
    message_text() -> str     # instruction / loading / failure sentence, "" when a context is shown
    focus_text()              # the caller's choice; showing a state never takes the focus
    attributes: title_line, range_line, notes_line, body (read-only QPlainTextEdit), go_button, back_button
```

* Input is the existing frozen `app.context.QuotationContext` (verified by A9.3b) plus the document name that the
  caller supplies. The widget does not load, verify, navigate or change any window state; it keeps no reference to a
  session, worker or project. Qt signals follow the existing convention (`Signal()` on a QWidget subclass, as
  `ExactTextEdit.refused`).
* Fixed Spanish texts are module constants (`\u` escapes, like `messages`), because adding to `messages.py` was out
  of scope. They may move there in A9.3c2b. A failure sentence is supplied by the caller and must be content-free.

## 3. Exact-text rendering

* The body is a read-only `QPlainTextEdit` (no HTML interpretation, no rich paste). `show_context` clears the
  document and makes exactly three `QTextCursor.insertText` calls: available context before, the quotation
  (`context.text`, the verified snapshot), available context after. An UNAVAILABLE side contributes `""` even if a DTO
  carried text. Nothing is added: no ellipsis, quotation marks, replacement character or markup.
* The quotation is told apart by format only: bold **and** underlined. The other two pieces get an explicit
  normal-weight, no-underline format. No UTF-16 offset is computed; the caret is placed at the quotation start with
  the position Qt itself reported after inserting the first piece, and made visible.
* Fidelity check (the method of `text_bridge`): `QTextDocument.toRawText()` must equal the text with each LF replaced
  by U+2029. `toPlainText()` is never used (it turns NBSP into a space and U+2028/U+2029 into LF; a test pins that
  difference). If Qt cannot hold the text exactly (lone CR, U+FDD0, U+FDD1 are treated by Qt as block or frame markers)
  the body is emptied and the preview shows the fixed failure sentence; the text is never shown approximately.
* U+2029 in source text becomes a block break in Qt, which is indistinguishable from an LF in `toRawText()`; that is
  the same, accepted limitation as the existing document viewer (it is not a conversion of content in a way the check
  could detect or the reader could see).
* Undo/redo is disabled so no earlier text survives in a hidden stack; every `show_*` clears the document first.

## 4. Unicode preservation (tests)

Parametrized over twelve synthetic texts, each checked for raw text and for formatting runs: ASCII with accents,
astral characters (U+1F600), combining marks (also stacked), ZWJ family sequences, NBSP, LF (inside and at both ends of
the quotation), U+2028, U+2029, a mixed text, tabs and control characters, private use and U+10FFFF/U+FFFE. Also: the UTF-16
length of the document equals that of the text; HTML-looking source text is shown literally; empty before/after;
the output of the real `context_window` engine on a Unicode text equals `text[before.edge:after.edge]`; texts Qt cannot
hold exactly fail closed.

## 5. Historical revision presentation

* `is_current_revision=False` is a normal context, never an error: header "Revisión anterior (n.º N): no se puede ir a
  la cita"; "Revisión actual (n.º N)" otherwise.
* **Ir a la cita** is enabled only for `can_navigate=True` **and** a current revision. For a historical revision it is
  disabled whatever the caller passes, with the accessible description and tooltip "Esta cita pertenece a una
  revisión anterior del documento y no se puede ubicar en el texto actual." Enabling it would need an explicit change
  here, together with an exact supported path (none exists in M1).
* Navigation is recomputed on every `show_context`; loading, empty and failure disable it.

## 6. Keyboard, accessibility, geometry

* Body: read-only, `TextSelectableByMouse|ByKeyboard`, focusable, `Tab` leaves it (`tabChangesFocus`); Ctrl+A and
  Shift+arrows select, typing and Delete change nothing. Tab order: body, **Ir a la cita**, **Volver a atributos**.
  No shortcut was added (no global shortcut; no Escape binding). `focus_text()` exists for the caller.
* Accessible names: buttons carry their text; the body is named per state ("Texto de la cita con su contexto",
  "Ninguna cita seleccionada", "Cargando el contexto de la cita", "No se pudo mostrar el contexto de la cita") and its
  accessible description is the document, range, revision and sides/splits line (never the research text).
  Headers are one elided line each (`ElidedLabel`: whole text as accessible name; the tooltip is the escaped, literal
  text, so a name that looks like HTML is not rendered as such).
* Statuses are stated explicitly in the third line: `Antes:` / `Después:` as "N puntos de código" or "no disponible";
  `Inicio:` / `Fin:` as "no divide un carácter compuesto", "divide un carácter compuesto (grafema)", "sin determinar".

Measurements (`QWidget` of 900 px width; native = `ASPICIOQDA_UI_TEST_PLATFORM=windows`, Segoe UI 10 pt; offscreen =
Sans Serif 9 pt):

| | minimumSizeHint | sizeHint | buttons (go/back) | body at 110 px area | body at 180 px area |
|---|---|---|---|---|---|
| native | 222 x 108 | 222 x 152 | 81 / 117 x 28 | 30 px (about 1 line) | 100 px |
| offscreen | 412 x 90 | 412 x 134 | 158 / 230 x 20 | 48 px | 118 px |

Rows are one line of constant height (21 px native). All six children lie inside the page at 110 and 180 px. The
minimum width is the two buttons plus margins and is identical for any text or name length; the body asks for no
width (`Ignored`), the horizontal scroll bar is off, text wraps anywhere and the page scrolls vertically. No fixed
width or height, no new window. Finding: at the native 110 px minimum the body shows only about one line (it scrolls);
108 px leaves 2 px of slack, so a larger font or display scaling can exceed the area's 110 px floor. The attribute panel
(`setMinimumHeight(110)`) has the same dependence; A9.3c2b must measure inside the real splitter.

## 7. Tests

`tests/ui/test_ui_a93c2a_context_preview.py`, 78 tests (all synthetic DTOs; no session, worker, window or project):
four states and no stale text after loading, failure, empty; exact raw text and format runs for twelve Unicode cases;
NBSP vs `toPlainText`; no added characters; HTML literal; fail-closed texts; real engine window; current and
historical revision, caller refusal, navigation recomputation; signals in every state and no side effect from a click;
available/unavailable sides (even a leaky DTO), nine split combinations and UNDETERMINED; long names (elision, full
accessible text, literal tooltip, blank name, constant height, no size change); long text scrolling without growing the
page, caret and scroll at the quotation and reset on a new state; read-only/selectable/focusable body, keyboard
selection, no focus theft, button and body accessible names, tab order; size hints inside 110 to 180 px, no fixed
width, a 110 px area, embedded without new windows.

Mutation checks (temporary, reverted): no bold/underline fails 20 tests; historical made navigable fails 4; fidelity
check removed fails 1. The file also passes on the native Windows platform (78 passed).
One test-oracle correction during the work: Qt starts a block for U+2029 as well as LF, so the formatting oracle splits on both.

## 8. Final gate

`tools\check.py` on the final tree: source scan, research baseline, ruff format, ruff check, mypy and import-linter
(8 contracts kept, 0 broken) PASS; pytest 2794 passed, 2 environmental skips (2716 + 78 new); large group 85 passed.
The first full run of the final tree stopped at the static stages: 13 ruff E501 (long docstring and comment-rule lines)
and 2 mypy findings in the new test file (an assertion narrowing a property, and `focusWidget()` being optional). They
were fixed in the new files only (no behaviour change, tests unchanged in number), the stale run was discarded, and the
whole gate was run again from the start. This section was filled in after that run; only this markdown text changed
afterwards. Source and test files are ASCII (`\u` escapes, as in `messages.py`) with LF line endings.

## 9. Prerequisites for A9.3c2b

* Add the widget to the bottom area with a `QStackedWidget` alternating with the Atributos panel (not touched here);
  keep the splitter bounds (`setChildrenCollapsible(False)`, 110 minimum) and measure the real minimum height natively.
* `_context_seq`, strict latest-request-wins, coalescing, selection identity (`reply.request` vs current selection),
  project-close invalidation, generation checks (A9.3c1 section 11). Call `show_loading()` when a request is submitted
  and `show_empty()` on selection clear, project close or stack switch.
* Map `ErrorInfo` to content-free Spanish failure sentences using `ErrorInfo.integrity` (the codes collide) and add the
  `LoadQuotationContext` busy label.
* Decide `can_navigate` from the displayed revision (only a quotation of the displayed revision is navigable) and wire
  `go_to_quotation_requested` to the existing navigation; wire `back_to_attributes_requested` to the stack.
* Resolve and display the document name for the header (verified by the caller).
* Optionally move the fixed texts to `messages.py`, add a local Escape binding if wanted, and call `focus_text()` from the
  user action that opens the page.
