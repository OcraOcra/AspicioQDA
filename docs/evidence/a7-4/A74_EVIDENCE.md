# A7.4 evidence: typed document attributes

Baseline: `d97db926bbebecfcd7309e3c6dfc34e3525d373f` (A7.3), clean tree, gate 1801 passed / 2 skipped / 46 large / 8 contracts
(re-run before editing: same result). Python 3.15.2, SQLite 3.53.4, Windows 11. All data synthetic. No schema change, no
migration change (`schema.py`, `migrations.py`, the pinned hashes and `pyproject.toml` are untouched). The behaviour is
specified in UX_WORKFLOWS (typed document attributes) and ARCHITECTURE section 3 (typed document attributes); this file
records measurements and observations. A7.5 (closeout) and the filters of A9 are not part of this stage.

## Final gate

`.venv\Scripts\python.exe -I tools\check.py` on the tree of the commit (apart from this evidence directory, which the gate
does not read):

| Step | Result |
|---|---|
| source scan, research baseline, ruff format, ruff check, mypy | PASS |
| import-linter | PASS, 8 contracts kept |
| pytest (normal) | **1932 passed, 2 skipped**, 46 deselected (baseline 1801 passed: +131 attribute tests) |
| pytest large | 46 passed |

Existing tests that had to change, each for a reason that follows from this stage and with its intent kept:

- `tests/storage/test_repo.py::test_revisions_cannot_be_changed_through_the_repository` (the mutating-repository guard):
  extended for exactly the three new mutators (`update_attribute`, `delete_attribute`,
  `replace_document_attribute_values`), their four statements (two `UPDATE`, two `DELETE FROM`) and the columns each
  `UPDATE` may set (never ids, the type or creation metadata). Every earlier assertion is unchanged.
- `tests/ui/test_ui_interaction.py::test_busy_indicator_and_request_states` expects two queued reads instead of one after a
  document selection (the document and its attributes), and
  `test_out_of_order_and_stale_replies_never_change_the_display` expects four replies (two of them the attribute reads,
  which it now also delivers and checks).

## Tests added (131)

- `tests/storage/test_repo_attributes.py` (8): the repository functions against plain SQL: exact reads, names unique by exact
  text (NFC and NFD apart), only name and description may change (the type is immutable, also without values), planned
  and applied value batches, a failing batch leaves every value as it was, deletion removes exactly its values.
- `tests/app/test_app_attributes.py` (89): the commands and queries. Names (policy, NFC and NFD, exact storage, 128 code
  points), all four types with boundary and invalid values (28 digits, `-0`, `1.50`, `1e3`, Arabic-Indic digits,
  `2026-02-30`, year `0000`, `TRUE`, empty text, 1001 code points, U+0000, a lone surrogate), true, false and missing as
  three distinct states, several attributes on one document in one transaction, one attribute across documents, an
  invalid value spoils the whole batch (nothing written), unknown and malformed references, stale definition and value
  views before and inside the transaction, backup classification (none for create and additions to empty fields; a
  verified backup for rename, overwrite, clear, mixed and delete), a failed backup refuses every destructive command
  and changes nothing while creating and adding still work, rollback after an injected fault in every command,
  deletion preserves documents, revisions, quotations, codings, codes and groups, reopen persistence with full v2
  integrity (`check_full` clean and complete), and content-free errors and results (no names, descriptions or values).
- `tests/ui/test_ui_attributes.py` (34): panels and empty states, creating, editing (the type is shown, never chosen),
  deleting with the singular and plural confirmation, display of missing, false and true, one save for a whole dialog,
  stale views refused in Spanish, reopening, and the dialogs (one editor per type, **Sin valor** versus *No*, invalid
  input, the decimal-comma conversion needing a second **Guardar**, dates 0001 to 9999, a text editor that never rewrites
  a stored text it cannot keep). Strict latest-request-wins with replies delivered in the worst order: A to B to A; an old
  reply for the previous document arriving last; a value update followed by a same-document refresh; a definition edit
  followed by older loads; a deleted attribute never reappearing from an older read; an obsolete error that never clears
  newer results; a failed current load; project close with reads pending; window close during a value change.

## Large synthetic project (measurements only; no thresholds)

`tools/attributes_benchmark.py`, 5 runs on a fresh copy of the Stage 6a large project (11.51 MiB: 1.9 M and 1.0 M code
point documents, 5,404 quotations) plus 300 small documents; 20 attributes of the four types and 6,000 values. Wall clock in
this process, milliseconds. Raw runs in `attributes-benchmark.json`.

| Operation | Median | Min | Max |
|---|---|---|---|
| define 20 attributes (total) / one attribute | 90.3 / 4.5 | 82.2 / 4.1 | 104.6 / 5.2 |
| list the 20 definitions with their counts, first call / repeated | 1.2 / 0.95 | 1.1 / 0.90 | 1.3 / 0.98 |
| read one document's attributes (20 values) | 1.2 | 1.1 | 1.3 |
| assign all 20 values of one document in one batch, no backup | 8.8 | 7.2 | 8.9 |
| assign all 20 values to each of 299 documents, no backup: per document / total | 11.7 / 3,485 | 11.5 / 3,431 | 11.9 / 3,556 |
| overwrite the 20 values of one document (includes the verified backup) | 4,948 | 4,925 | 5,046 |
| clear the 20 values of one document (includes the verified backup) | 4,960 | 4,939 | 5,300 |
| rename a definition (includes the verified backup) | 4,985 | 4,945 | 5,101 |
| delete a definition with its 299 values (includes the verified backup) | 5,083 | 4,979 | 5,978 |
| reopen the project (includes its open backup) | 5,139 | 5,079 | 5,633 |
| after reopening: list definitions / read one document's attributes | 1.27 / 1.19 | 1.24 / 1.16 | 1.47 / 1.32 |

Reading: the attribute commands and reads cost milliseconds and their variability is small. Every destructive command costs
about 5 seconds because it takes a new verified backup of the whole 11.5 MiB project (the project changed since the
previous backup, so none was reusable); that cost is the backup, not the attribute work, and the UI runs it on the worker
thread with a busy indicator. No threshold is claimed.

## Native Windows GUI smoke test

`tools/gui_smoke_attributes.py` on the native `windows` Qt platform, window 1280 x 720, real `MainWindow`, real worker thread
and real dialogs (only the file chooser is scripted; a script-owned timer fills in and presses the real dialogs). 31 checks,
all true; `gui-smoke-attributes.json` and `screenshots/` (all inspected). Covered: empty panels; a whitespace-only name
(Guardar disabled with the reason); definitions of the four types, one with a 100-character Unicode name (accents, an
em dash, an emoji sequence, a combining accent) that wraps in the table and scrolls in the one-line name field; the type
selector present only when creating; editing a definition (the type is shown, with the note that it cannot change);
the value dialog with an invalid number (feedback under the field, Guardar disabled), a decimal comma converted and
confirmed by a second Guardar, a Sí/No *No* beside a Sí/No *Sin valor*, a boolean that needs an explicit choice after
**Sin valor** is unchecked; one save with no backup for additions; an overwrite plus a clear with a verified backup;
deletion confirmations with "2 valores" and "1 valor de documentos" (the safe button is the default); every button of the
attribute panel and every action of the **Grupos** toolbar visible at 1280 pixels (no overflow menu); the lock released
and the worker finished. An independent read-only SQLite connection on the closed file confirmed the definitions, the
remaining values and the unchanged documents and revisions.

Findings fixed after the first inspection of the screenshots (the first runs passed every check):

- The value dialog was too small and cut off the last row's note; it is larger, the spare height goes below the last row,
  and the note is shorter.
- The definitions table left empty space at the right; its name column now takes it.
- An unset Sí/No showed a greyed *Sí*, which read like a value; it now shows an empty choice (*(sin valor)*) and
  unchecking **Sin valor** requires an explicit choice (Guardar is disabled until then).
- A column title and its empty-state hint were two rows; they are one row (title, then the hint when there is one).
- A stored text containing a no-break space, a CRLF or a Unicode line separator would have been rewritten by an innocent save
  (`QPlainTextEdit` returns them as a space and line feeds): such a text is now shown read-only (it can be left as it is or
  cleared with **Sin valor**), and typing or pasting those characters is refused with a message instead of being converted.

## Window behaviour found while building the panel

The first version made the existing
`tests/ui/test_ui_large_document.py::test_a_late_target_is_visible_exact_and_painted_after_a_cross_document_navigation`
fail intermittently (11 of 16 repeated runs of its three parametrizations; 0 of 5 runs on the baseline `d97db92`): the
window width grew by 24 pixels while a document was displayed, moving the text viewport. The cause was the busy
indicator in the window header, a label that is never elided: its text widens the window's minimum width, and the two
new read requests (`LoadAttributes`, `LoadDocumentAttributes`) had long busy messages ("Cargando los atributos del
documento...") that appeared exactly while a document was being shown, whereas every other read uses the short default
"Cargando...". The two entries were removed from the busy-message table, so the reads use the same default. (Found by
elimination: a dock instead of a splitter, hint labels that wrapped or changed visibility, and an explicit window size were
tried first and were not the cause.) The panel still uses plain `QToolButton` rows instead of nested `QToolBar` widgets, and
its tables and hint labels use size policies that ignore their content, so nothing in it can size the window.

## Document-deletion compatibility

Unchanged from A7.3: no delete-document command exists, so the `RESTRICT` reference from `document_attribute_value` to
`document` breaks nothing today. The future command must delete the document's values (and memberships) explicitly in its
transaction and report those counts (ARCHITECTURE section 3). It is not implemented here.

## Not done in A7.4

Filters by attribute and comparison (A9, A11), case management, search, highlighting, ADR changes, new dependencies, a
document-deletion command, localized thousands separators, partial dates, editing one attribute across several
documents at once. The existing **Códigos** toolbar overflow at 1280 pixels is untouched. The A7 closeout (A7.5) has not
begun, and A7 and A9 are not complete.
