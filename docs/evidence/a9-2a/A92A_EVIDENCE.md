# A9.2a evidence: retrieval-filter options query and worker requests

Status: **implemented and verified.** Branch `m1/a9`, on `ead83b614858df36fd77c610e14b24297e61a58f` (A9.1d); written 2026-11-10.
Scope is A9.2a only: a read-only options query and two typed worker requests. **The worker capabilities are not exposed through the
GUI**: no widget, no dialog, no main-window change, no visible change; nothing in the window submits the new requests yet. No
retrieval-algorithm, domain, storage, schema, migration, dependency, ADR, MVP-scope or golden change. Synthetic data only. Nothing
pushed, merged or rebased.

## 1. Verified baseline (including the initial failure)
| Check | Result |
|---|---|
| `git rev-parse HEAD`, branch, `git status --short` | `ead83b614858df36fd77c610e14b24297e61a58f`, `m1/a9`, empty |
| **First** run of the untouched gate | **FAIL**: 7 of 8 PASS; pytest **1 failed, 2329 passed, 2 skipped**; large 72 passed. The failure was `tests/storage/test_project_lock.py::test_repeated_sessions_leak_no_handles` (`assert 219 <= 217`, Windows process handle count). Work stopped here and was reported. |
| That test alone, once | passed (1 passed) |
| `tests/storage/test_project_lock.py` as a whole, five repeated runs | passed each time (32 passed x 5) |
| **One authorized retry** of the complete gate on the unchanged repository (no other process running, nothing modified) | exit 0, 8 of 8 PASS: **2330 passed, 2 skipped, 72 large passed, 8 contracts kept** |

The retry matches the reported A9.1 final gate exactly, and only then did implementation start. **Unresolved concern:** the failure is
an intermittent handle-count check; the isolated and repeated passes show intermittency, they do **not** prove that no handle leak
exists. The test, its threshold and every other test were left untouched (not skipped, weakened, quarantined or marked xfail), and
`test_project_lock.py` is not modified by A9.2a. The reliability of that check should be looked at separately; it is not claimed fixed
or explained here.

## 2. The options-query contract (`app/retrieval.py`, `app/document_filters.py`)
```
retrieval_filter_options(session: ProjectSession) -> RetrievalFilterOptions

RetrievalFilterOptions (frozen, slotted)
    documents: tuple[DocumentChoice, ...]     # DocumentChoice(document_id: DocumentId, name: str), list order
    filters:   DocumentFilterOptions          # the A7.6 DTO itself, not a copy or a lookalike
    document_ids -> frozenset[DocumentId]
```
- **Documents**: every document, in the established list order (creation time, then id: `repo.list_documents`, the order of
  `list_documents` and of the A7.6 results). The window sorts with locale collation, as for the navigator. `DocumentChoice` is new only
  because `DocumentSummary` carries revision facts that need one extra read per document and that a dialog does not use.
- **Options**: exactly `DocumentFilterOptions` (groups with member counts; attributes with their type, distinct stored canonical values
  with counts in type order, and the missing-value count). Missing remains distinct from `false` (tested: `Activo` has `true` 2,
  `false` 1 and 3 missing). NFC and NFD texts and a no-break-space variant stay distinct values; nothing is normalized or repaired.
- **Reuse, no duplication**: `document_filter_options` was split into `read_document_filter_options(read)` (the former body, unchanged) and
  a two-line wrapper that opens `store.read()` and calls it. `document_filter_options` keeps its signature, result and errors; no
  canonical-value logic was copied. `include_selected` works unchanged on `options.filters` (tested).
- **Errors**: fail closed as in A7.6. A stored attribute with an unknown value type raises the same `AppError` class, code and detail
  from both functions; nothing partial is returned (tested on a deliberately damaged copy).

## 3. Single-read consistency proof
`retrieval_filter_options` opens one `store.read()` and, inside it, reads the document list and calls `read_document_filter_options(read)`,
which uses the caller's transaction. Evidence, all in `tests/app/test_app_a92a_filter_options.py`:
- `store.read` is counted: exactly one read per call; `store.transaction` is replaced by a function that fails: never a write.
- `read_document_filter_options` called inside a caller's read opens neither a nested read nor a write.
- **Snapshot**: after the documents are read and while the options are being read, a second SQLite connection tries
  `BEGIN IMMEDIATE`, an `UPDATE document SET name = ...` and `COMMIT`; the commit is refused (`blocked`), so the two parts cannot see
  different states. `options.filters.document_count == len(options.documents)`.
- The project file's tables are identical before and after, and `check_full` reports a clean, complete project.

## 4. Worker request and response contracts (`ui/worker.py`)
| Request (frozen, slotted) | Fields | Reply value |
|---|---|---|
| `LoadRetrievalFilterOptions` | none | `RetrievalFilterOptions` |
| `LoadFilteredCodeRetrieval` | `code_id: CodeId`, `include_subcodes: bool`, `criteria: RetrievalFilter` | `FilteredRetrieval` (carries the criteria it answers) |
- Dispatch: `case LoadRetrievalFilterOptions()` calls `retrieval_filter_options(self._require())`; `case LoadFilteredCodeRetrieval()` calls
  `retrieve_filtered(self._require(), code_id, include_subcodes, criteria)`. Both were added to the `Request` union. No matching logic was
  rewritten, no connection or transaction is opened by the worker, and it touches no widget.
- **Unchanged**: `Reply(request_id, request, value, error)`, `ErrorInfo`, `_execute`'s mapping (`InternalError` to `internal`, `AppError` to
  `refusal`, anything else to `UNEXPECTED`), the one-worker-thread in-order queue, `LoadCodeRetrieval`, `LoadFilterOptions` and
  `LoadFilteredDocuments`. `ui/messages.py` was not touched: there is no read-only classification table, and, like the A7.6 reads, the
  new reads have no busy message.
- **Freshness and generation**: the worker answers every request, in submission order, with the very request object it answers
  (`reply.request is request`, tested). It does not decide which reply is newest and holds no sequence number or project generation
  (those live in the main window); a second mechanism was deliberately not added.

## 5. Tests added (25)
`tests/app/test_app_a92a_filter_options.py` (12): options equal `document_filter_options`; documents complete and ordered; immutability;
empty project; canonical values, counts and missing-versus-false; `include_selected` compatibility; one read and no write; helper opens no
transaction; no interleaving write (snapshot); read-only and clean project; fail-closed parity with A7.6; A7.6 public signatures unchanged.

`tests/ui/test_ui_a92a_worker.py` (13), a real `SessionWorker` thread driven directly (no `MainWindow`, no request sequence): options
request equals the application DTO and its `filters` equal the A7.6 options; options documents equal the worker's `LoadDocuments`;
filtered request returns `FilteredRetrieval` equal to the application result, with the criteria, and narrower than the unfiltered one;
the toggle travels; empty criteria equal `LoadCodeRetrieval`; existing `LoadCodeRetrieval`, `LoadFilterOptions`, `LoadFilteredDocuments`
unchanged; the `Request` union and request immutability; typed errors travel unchanged (`REFERENCE_NOT_FOUND` for an unknown code, group
and document, a non-canonical value, `CONSTRAINT_VIOLATION` `criteria_type` for the wrong criteria type) and the worker keeps serving after
each; replies are in submission order with the request echoed; no open project gives `INTERNAL`/`no_open_project`, and reopening serves
again (the generation of an open project is the window's business, not tested here by design); one read and no write transaction
through the worker; the project file is byte-identical after both requests.

## 6. Compatibility and regression
- The A9.1a goldens (`tests/app/golden/a9_1a_baseline.json`, hashes pinned) were not changed or regenerated; their tests pass.
- The A9.1c oracle tests and the A9.1d large oracle campaign pass unchanged (72 large tests green); the existing Stage 6b, A7.6 and UI
  retrieval and filter tests pass unmodified.
- No existing test was edited. Changed files: see section 8.

## 7. Full gate (`.venv\Scripts\python.exe -I tools\check.py`)
Two runs after implementation, both reported:
1. **First final run: FAIL (mypy only).** 7 of 8 PASS in substance, but mypy reported 11 typing errors in the new
   `tests/ui/test_ui_a92a_worker.py` (reply values are typed `object`; plain `str` ids where `NewType` ids are expected). pytest passed
   (2355 passed, 2 skipped) and the large suite passed (72). The test file was fixed (a typed `Harness.value(request, kind)` helper and
   `DocumentGroupId`/`DocumentId`/`AttributeId` wrappers); no production code and no expectation was changed for this.
2. **Second final run (after the fix, nothing else changed): exit 0, 8 of 8 PASS.**

| Phase | Result |
|---|---|
| source scan, research baseline | PASS |
| ruff format | PASS, 220 files already formatted |
| ruff check | PASS |
| mypy | PASS, no issues in 172 source files |
| import-linter | PASS, **8 contracts kept, 0 broken** (layers, Qt-free modules, regex, sqlite3, public storage API, no file-system internals, no network, no LLM) |
| pytest | PASS, **2355 passed, 2 skipped** (the two symbolic-link privilege skips), 72 deselected: 2330 baseline + 25 new |
| pytest large | PASS, **72 passed** |

The handle-count test passed in both post-implementation runs, which does not settle the concern in section 1. This section was written
after the second run; no source or test file changed afterwards.

## 8. Changed files
`src/aspicioqda/app/document_filters.py` (reader-level helper), `src/aspicioqda/app/retrieval.py` (DTOs and query),
`src/aspicioqda/ui/worker.py` (two requests), `tests/app/test_app_a92a_filter_options.py`, `tests/ui/test_ui_a92a_worker.py`,
this file. No UI widget, `main_window.py`, schema, dependency, ADR, golden or `test_project_lock.py` change.

## 9. Requirements for A9.2b and A9.2c (not done here)
**A9.2b (dialog, needs the user's approval where it touches UX/MVP scope):** the retrieval-filter dialog built on
`RetrievalFilterOptions` (document list with ids and names, `filters` for groups and attributes, `include_selected` so a selected value that
nobody holds still shows and can be unchecked, `ambiguous_values` labels); Spanish terms, accessible names and keyboard operation in
`UX_WORKFLOWS.md`; the rule for criteria whose group, attribute or document disappeared (explicit pruning with a banner, never silent); whether
the filter is session-only and how it relates to the navigator filter. It submits `LoadRetrievalFilterOptions` when it opens.

**A9.2c (main-window consumer):** submit `LoadFilteredCodeRetrieval` with the per-panel request sequence of Stage 6b.2 (strict
latest-request-wins: a reply applies only if it answers the newest request **and** still matches the selected code, toggle and active
criteria, using `FilteredRetrieval.criteria`); project generation checks as for other reads; the one-line summary with the four counts;
error and empty states; a busy message if the window needs one. The worker must stay free of freshness logic.

**Still open from A9.1 and later:** context preview, export of a filtered retrieval, comparative retrieval, the `ARCHITECTURE.md` and
`UX_WORKFLOWS.md` updates, and the unresolved handle-count reliability concern in section 1.
