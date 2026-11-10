# A9.2b evidence: standalone retrieval-filter dialog

Status: **implemented and verified (final gate: section 9).** Branch `m1/a9`, on `4a1098a844a46d79ff0cb4ee5b111d646fde78d5`
(A9.2a); written 2026-11-10. Scope is A9.2b only: a standalone `RetrievalFilterDialog` that receives `RetrievalFilterOptions` and a
`RetrievalFilter` and returns a new `RetrievalFilter`. **It is not connected to the main window and executes no retrieval**: nothing in
the application constructs it yet. No worker, application, domain, storage, schema, migration, dependency, ADR, MVP-scope, golden or
`main_window.py` change. Synthetic data only. Nothing pushed, merged or rebased.

## 1. Verified baseline
| Check | Result |
|---|---|
| `git rev-parse HEAD`, branch, `git status --porcelain` | `4a1098a844a46d79ff0cb4ee5b111d646fde78d5`, `m1/a9`, empty |
| `.venv\Scripts\python.exe -I tools\check.py` on the untouched tree (run before any file was created) | exit 0, 8 of 8 PASS: pytest **2355 passed, 2 skipped**, large **72 passed**, import-linter **8 contracts kept**, mypy clean (172 source files), ruff format/check clean |

The baseline is exactly the reported A9.2a gate. The handle-count test noted as intermittent in A9.2a section 1 passed.

## 2. Dialog input/output contract (`src/aspicioqda/ui/filter_dialog.py`)
```
RetrievalFilterDialog(parent: QWidget | None, options: RetrievalFilterOptions, selected: RetrievalFilter)
    .retrieval_filter() -> RetrievalFilter      # a NEW immutable filter: ids and exact stored canonical values
    .criteria()         -> DocumentFilter       # inherited: the group-and-attribute part only (no stale references)
    RetrievalFilterDialog.ask(parent, options, current) -> RetrievalFilter | None   # modal; None on Cancelar / Escape
```
- **Input is never modified**: `RetrievalFilter` and `RetrievalFilterOptions` are frozen; Apply and Cancel both leave the criteria passed
  in equal (tested, including that the options DTO is not mutated by the zero-count additions).
- **Output**: `RetrievalFilter.of(document ids, DocumentFilter.of(groups, conditions))`. Names and labels never enter it; the choices carry
  `("document", id)`, `("group", id)`, `("value", attribute id, exact value)` and `("missing", attribute id)`.
- **Semantics** are those of the domain, not re-implemented: documents OR; documents AND groups AND attributes; groups OR; attributes AND;
  values OR within an attribute; "Sin valor" distinct from boolean `false`; an empty dimension imposes nothing. The tests confirm the
  output with `domain.retrieval_filter.passes`.
- **Session-only and standalone**: no SQLite (a patched `sqlite3.connect` is never called), no file written, no `QSettings`, no import of
  storage, the worker or the main window (an AST test), no navigator-filter state, no retrieval request. Main-window ownership, refresh and
  project-close resetting are A9.2c.

## 3. Reuse of A7.6 (composition by a small extension)
`RetrievalFilterDialog` **subclasses** `DocumentFilterDialog` and adds only the documents. Groups, attribute sections, "Sin valor",
canonical values, counts, ambiguous-text labels, Clear-all, Apply/Cancel buttons and tab order are the inherited code; no matching or
canonical-value logic was copied. Changes to the existing class (all behaviour-preserving, A7.6 tests untouched and passing):
1. `self.explanation` keeps the explanation label (it was a local) so the subclass can set its text;
2. `criteria()` reads a choice as "Sin valor" only for kind `"missing"` (it treated every non-group, non-value kind as missing); this
   is what lets other kinds coexist and changes nothing for the four existing kinds.

The subclass uses only the base's `_section`, `_choice`, `_choice_hint`, `_choices` and `_first_choice`, which are in the same module and
documented as the extension surface by this use; it reorders sections with the public `takeTopLevelItem`/`insertTopLevelItem`.
`DocumentFilterDialog.criteria()` still ignores group ids the options do not know (A7.6 behaviour, a test pins it); the retrieval dialog
keeps them (section 5).

## 4. Document-selection behaviour
- A **Documentos** section in front of **Grupos de documentos** and **Atributos**, in Spanish collation of the name, then exact code
  points, then id (`sorted_by_name`, as the window's other lists). `RetrievalFilterOptions.documents` carries list order; sorting is done here.
- A document is checked by **stable id**. Two documents with exactly the same name stay two choices; each label gets `(id <prefix>)`, the
  shortest prefix of at least 8 characters that tells the twins apart (the first version used a fixed 8 characters and a test with
  low-entropy ids showed it could collide; fixed before anything was committed). The tooltip adds the full id.
- Look-alike or invisible names (NFC and NFD, no-break space, trailing space) are separate choices labelled with their code points, with the
  existing `ambiguous_values` and `messages.codepoints_text` (e.g. `Educación [U+0301@9; 10 car.]`). Tooltips hold the whole name.
- Empty project: the section shows the hint *No hay documentos.*; empty groups and attributes keep the A7.6 hints.
- **References that no longer exist** (a document, group or attribute the options do not list): shown in a first section **Ya no existen**,
  checked, labelled *… que ya no existe (id)*, kept in `retrieval_filter()` until unchecked or cleared. They are never dropped merely
  because the options are absent, and never invented when they are known. Deciding to prune them is A9.2c.

## 5. Zero-count values, false versus missing, Unicode
- A selected canonical value that no document holds is added **inside the dialog** with `include_selected` (the DTO is not mutated), listed
  with count `0`, checked, with the A7.6 tooltip, and unchecking it removes only it. It is never replaced by another value (tested).
- `false` and **Sin valor** are separate choices with separate output (`{"false"}` versus `include_missing=True`), tested together and
  alone; a document with no value passes only the missing-only condition.
- Numbers, dates and booleans display as the person reads them (`-1,5`, `Sí`) and return the canonical text (`-1.5`, `true`).
- NFC and NFD attribute values and document names stay distinct and return the exact selected text or id.

## 6. Spanish UX, keyboard and accessibility (offscreen tests and the native smoke)
New texts are constants in `filter_dialog.py` (`RETRIEVAL_*`), because `messages.py` is outside this increment's authorized files; moving them
into `messages.py` is a mechanical follow-up. Title *Filtrar citas codificadas* (the panel's own name, "Citas codificadas"); explanation with the
(O)/(Y) rules of A7.6 plus *Este filtro solo vale para esta sesión y no es el de la lista de documentos*; tree accessible name *Opciones del
filtro de citas codificadas*; buttons **Aplicar**, **Cancelar**, **Quitar todos** (the existing ones). Every choice has a tooltip.
- Keyboard (tested): Space checks and unchecks, Down/Up move between choices (resting on headings, never on hint rows), Tab leaves the list
  for the buttons, Escape rejects, Enter on the default **Aplicar** accepts.
- A scripted test is not a manual accessibility review and says nothing about screen readers.

## 7. Geometry
- Initial size 540 x 560 and tree minimum 360 x 280 are the A7.6 values. Offscreen: 300 documents or extremely long names leave
  `minimumSizeHint()` and `sizeHint()` equal to those of the short dialog; the tree has no horizontal scrollbar and elides on the right.
- Native Windows smoke (`tools/gui_smoke_a92b.py`, 14 of 14 checks true, platform `windows`): dialog 540 x 560, minimum 382 x 360 with
  short and with about 270-character names alike. The screenshot showed the stale section, documents, group and attribute sections correctly,
  with long ids elided. Not claimed: other DPI scales, other themes, or a very small screen.

## 8. Tests and regression
`tests/ui/test_ui_a92b_retrieval_filter_dialog.py`: **32 new tests** (empty criteria; documents in collation with twins; document-only ids;
the combined semantics; round trip of five criteria; stale references; Apply/Cancel/`ask` with the criteria unchanged; Clear-all; canonical
values; false versus missing; zero counts; empty collections and stale references over empty options; look-alike documents and values;
keyboard; Spanish texts; geometry; no SQLite and no files written; no storage, settings or window imports; independence of instances; A7.6
behaviour unchanged; the inherited group-and-attribute part). Targeted runs before the final gate: new file 32 passed; A7.6 dialog,
filter, geometry tests, A9.2a worker and options tests and the retrieval UI tests 91 passed. No existing test or golden was edited,
weakened or regenerated; the A9.1 goldens, oracle and the A9.2a worker contracts are untouched files exercised by the full gate.

`tools/gui_smoke_a92b.py` (new, native Windows, synthetic options, no project and no main window): preselected round trip with stale
references and a zero-count value, Cancel and Escape return `None`, a keyboard walk and Apply, Clear-all then Apply, geometry with long names.

## 9. Full gate (`.venv\Scripts\python.exe -I tools\check.py`)
Two complete runs after implementation, both reported:
1. **First run: FAIL (source scan only).** 7 of 8 PASS (pytest 2387 passed, 2 skipped; large 72 passed; mypy clean; 8 contracts kept), but the
   source scan refused 15 literal non-ASCII characters in the new code (it requires `\u` escapes; a scripted edit had written them
   literally). The characters were converted to escapes; no logic, test expectation or other file changed.
2. **Second run (after that fix, nothing else changed): exit 0, 8 of 8 PASS.**

| Phase | Result |
|---|---|
| source scan, research baseline | PASS |
| ruff format | PASS, 224 files already formatted |
| ruff check | PASS |
| mypy | PASS, no issues in 174 source files |
| import-linter | PASS, **8 contracts kept, 0 broken** |
| pytest | PASS, **2387 passed, 2 skipped** (the symbolic-link privilege skips), 72 deselected: 2355 baseline + 32 new |
| pytest large | PASS, **72 passed** |

The native smoke of section 7 was re-run after the escape fix: exit 0, 14 of 14 checks true. This section was written after the second run.

## 10. Changed files
`src/aspicioqda/ui/filter_dialog.py` (the only production file), `tests/ui/test_ui_a92b_retrieval_filter_dialog.py`,
`tools/gui_smoke_a92b.py`, this file.

## 11. Prerequisites for A9.2c (not done here)
1. **Open and own**: the main window submits `LoadRetrievalFilterOptions`, then calls `RetrievalFilterDialog.ask(window, options, current)`;
   it owns the session-only `RetrievalFilter`, independent of `_filter` of the navigator, and resets it when the project closes.
2. **Freshness**: the options request needs its own request sequence and the dialog survives an overtaking refresh as the A7.6 dialog does
   (`_filter_dialog_wanted`); `LoadFilteredCodeRetrieval` uses the Stage 6b.2 per-panel sequence and compares `FilteredRetrieval.criteria`.
3. **Metadata changes**: when a group, attribute or document is deleted, the window prunes with `RetrievalFilter.restricted_to` and says so
   (banner), as for the navigator filter; the dialog already shows what it is given and does not prune.
4. **Summary and states**: the one-line summary with the four counts, the active-filter indicator, a clear-filter action, empty and error
   states, and a busy message if needed; `UX_WORKFLOWS.md` and `ARCHITECTURE.md` still describe the retrieval filter as not reachable.
5. **Strings**: move the `RETRIEVAL_*` constants into `ui/messages.py` when that file is in scope.
6. **Prefix display**: for documents with identical names the label shows the shortest unique id prefix; the UX for that case is worth
   a look during the A9.2c acceptance.
