# A9.3c1 evidence: thread-safe context worker integration

Branch `m1/a9`, built on `a40afc6`. Scope: one new worker request (`LoadQuotationContext`) that runs the A9.3b
`app.context.quotation_context` query on the existing session-owning worker thread, one additive field on `ErrorInfo`,
focused tests and this document. Production change: `src/aspicioqda/ui/worker.py` only. No UI, `main_window.py`, message,
shortcut, selection handler, coalescing, layout, schema, migration, dependency, ADR, `app/context.py`, `storage/repo.py`
or A9.3a change.

## 1. Verified baseline

* Branch `m1/a9`, HEAD `a40afc6208cef24f320467acc4542abd627a200d`, clean working tree, before any repository edit.
* `.venv\Scripts\python.exe -I tools\check.py` run untouched first: source scan, research baseline, ruff format, ruff
  check, mypy, import-linter (8 contracts kept, 0 broken), pytest (2682 passed, 2 environmental skips) and the large
  group (85 passed) all PASS.

## 2. Who owns what (read from the code, not assumed)

| Question | Answer |
|---|---|
| Which thread creates `ProjectSession`? | The `SessionWorker` thread, inside `_handle` for `CreateProject` / `OpenProject` / `MigrateAndOpenProject`. Nothing else constructs one for the application. |
| Which thread owns the SQLite connection? | The same thread: `ProjectSession.__init__`, `ProjectStore` and `ProjectLock` each record `threading.get_ident()` at construction, the connection is opened with `check_same_thread=True`, and every use calls `_check_thread()` (`InternalError(WRONG_THREAD)` elsewhere). |
| How do existing read requests get their session? | `self._require()` inside `SessionWorker._handle`; `None` raises `InternalError(INTERNAL, reason=no_open_project)`. The GUI never sees the session. |
| How do results and errors reach the UI thread? | `SessionWorker.run` emits `replied(Reply)` and `request_started(int)` Qt signals; the window connects them, so Qt delivers them on the GUI thread (queued connection). A `Reply` carries the request object itself, an immutable DTO or a content-free `ErrorInfo`. |
| How does project generation invalidate old results? | `MainWindow._submit` increments `_generation` for lifecycle requests (`CreateProject`, `OpenProject`, `MigrateAndOpenProject`, `CloseProject`) and stores the generation in `Pending`. `_on_reply` treats a reply as stale when the window is closing or `pending.generation != self._generation` for a non-lifecycle request; stale replies call no handler and are logged `discarded`. |
| How does closing a project affect pending reads? | The worker runs strictly in queue order, so a read submitted before `CloseProject` is answered first, with its real result; the window then drops it as stale. A read submitted after the close fails with `no_open_project`. `begin_shutdown` refuses new requests and queues `CloseProject` plus a stop marker behind the accepted ones. |
| Does the worker serialize reads and writes? | Yes: one `queue.SimpleQueue`, one thread, one request at a time. No read ever runs concurrently with a write. |

Conclusion (Step 1 gate): `quotation_context` runs on the existing worker thread, through the existing worker-owned
session. No new executor, thread or connection, and no session ever crosses a thread. The condition to continue was met.

## 3. A9.3b.1 test adjustments (Step 2, read-only)

`git show a40afc6 -- tests/app/test_app_quotation_context.py` was read; nothing in it was modified here.

* The deleted test (`test_a_damaged_newer_revision_fails_the_query_closed`) pinned the behaviour the user approved
  changing (damage in a newer revision blocked a valid historical quotation). It is replaced by a parametrized test over
  four damage kinds that asserts the opposite *and* that the newer row is neither repaired nor rewritten, that nothing else
  is written, that `current_revision_text` and `repo.get_current_revision` still fail closed on the damaged revision, and
  that the quotation is correctly reported non-current.
* The quotation-owning revision remains fully verified: new tests damage it in the same four ways while a newer revision
  is intact and expect `IntegrityError(INVALID_STORED_RECORD)` with the owning revision's id, nothing repaired; when both
  revisions are damaged the owning one is the one reported; an own-revision failure still wins over the sequence lookup.
* No transaction assertion was weakened: the single-read-transaction test keeps `(reads, writes, max_depth, depth) ==
  (1, 0, 1, 0)` and "every handle is the same open transaction", and gains an exact call-order assertion
  (`get_quotation`, `get_revision`, `get_current_revision_seq`). The "no commit inside the snapshot" test only moves its
  interleaving hook to the function that is now the last read. The hashing test tightens from `count == 3/2` to the exact
  lists `[text, text]`.
* Conclusion: the changes reflect the approved metadata-only lookup; no substantive regression found.

## 4. Worker request / result contract

```python
@dataclass(frozen=True, slots=True)
class LoadQuotationContext:
    quotation_id: QuotationId
    anchor: CpRange  # typed: revision id + text hash + start + end; never a bare integer pair
```

* Added to the `Request` union (so it is exhaustive for `_handle`); it is **not** in the window's `CHANGES`.
* `_handle`: `quotation_context(self._require(), request.quotation_id, request.anchor)`, returned unchanged.
* Success: `Reply(request_id, request, QuotationContext, None)`. `Reply.request` is the submitted request object
  (identity, not a copy), `Reply.request_id` is the id `submit` returned and `_submit` stores in `Pending`. Replies arrive
  in submission order. These two are all the identity A9.3c2 needs; no competing sequence exists in the worker.
* The anchor object reaches `quotation_context` as the very same `CpRange` instance (test: identity), the DTO is the
  existing frozen `QuotationContext` with the full 160-code-point sides, never transformed, shortened or re-encoded.

## 5. Exact execution path

`GUI: window._submit(LoadQuotationContext(qid, anchor), ...)` -> `SessionWorker.submit` (queue) -> worker thread
`run` -> `_execute` -> `_handle` -> `app.context.quotation_context(session, qid, anchor)` -> `session_store(session)`
(owner-thread and open checks) -> `store.read()` (one read transaction) -> `repo.get_quotation`, `repo.get_revision`,
`repo.get_current_revision_seq` -> `text.context.context_window` -> `QuotationContext` -> `Reply` -> `replied` signal
-> GUI thread `_on_reply`. Revision loading, digest verification and segmentation all happen on the worker thread;
the GUI thread only receives the finished immutable DTO.

## 6. Transaction boundaries

The worker adds no transaction. Tests pin, through the real worker: exactly one `ProjectStore.read()` per request
(success and failure), never nested (`max_depth == 1`), zero `ProjectStore.transaction()` calls (patched to fail), and a
byte-identical project file, identical row counts and identical folder listing before and after repeated requests.

## 7. ValidationError versus IntegrityError transport

Finding: before this increment the worker mapped `ValidationError` and `IntegrityError` (both `AppError` subclasses)
to the same `ErrorInfo("refusal", code, reason)`. Codes and reasons overlap, so a stale request and a damaged project were
indistinguishable. For example `REVISION_MISMATCH` with reason `text_sha256` is raised both as `ValidationError` (the
caller holds an old hash) and as `IntegrityError` (the stored quotation hash disagrees with its revision), and
`REFERENCE_NOT_FOUND` with no reason is raised for an unknown quotation (validation) and for a missing source revision
(integrity, whose detail key is `entity`, not `reason`).

Change (additive, in `ui/worker.py` only): `ErrorInfo` gains `integrity: bool = False`, and `_execute` has an
`except IntegrityError` branch (before the generic `AppError` one) that sets it to `True`. Nothing else about the reply
changes: still `category == "refusal"`, same `code`, same `reason`, `refusal_kind` unchanged. Every existing construction
and every existing equality (`ErrorInfo("refusal", "REFERENCE_NOT_FOUND", None)` and so on) is unchanged because the field
defaults to `False` and `ValidationError`, `StorageError`, `UnsupportedContent` and session refusals never set it.

| Failure | `ErrorInfo` |
|---|---|
| unknown quotation | `refusal`, `REFERENCE_NOT_FOUND`, reason `None`, `integrity=False` |
| anchor differs (revision id / text hash / range) | `refusal`, `REVISION_MISMATCH`, reason `revision_id` / `text_sha256` / `range`, `integrity=False` |
| damaged own revision (text, text digest, length, original digest) | `refusal`, `INVALID_STORED_RECORD`, `integrity=True` |
| snapshot mismatch, range out of bounds, quotation of another document, missing source revision | `refusal`, `SNAPSHOT_MISMATCH` / `RANGE_OUT_OF_BOUNDS` / `REVISION_MISMATCH` (reason `document_id`) / `REFERENCE_NOT_FOUND`, `integrity=True` |
| anchor that is not a `CpRange` | `internal`, `INTERNAL`, reason `not_an_anchor` |
| no open project | `internal`, `INTERNAL`, reason `no_open_project` |

No failure is ever converted into a successful or empty context: every failure test asserts `reply.value is None`.
`ErrorInfo` repr and the captured logs contain no quotation or context text (the worker logs nothing).

A damaged project cannot be opened by the worker at all when the damage is visible to the open-time storage checks
(`DATABASE_CORRUPT`, `refusal_kind=damaged`); the integrity tests therefore damage the project from outside while the
worker holds it open, exactly as an external tool could and as the A9.3b tests do.

## 8. Generation and project-close behaviour

Unchanged and reused. Worker-level tests: no open project -> `no_open_project`; close then reopen serves again; a request
queued before `begin_shutdown` is answered (in order, before the close) and a later `submit` raises `RuntimeError`.
Window-level tests (through the existing `_submit`, no `main_window.py` change): a context request submitted before a
`CloseProject` is answered by the worker but never reaches its handler and is logged `discarded`; a current-generation
reply reaches its handler with a DTO equal to the application result, and a failure reaches the error handler with the
exact `ErrorInfo` above.

## 9. Regression tests

`tests/ui/test_ui_a93c1_context_worker.py`, 34 tests: current and historical revision requests equal to the application
result; exact typed anchor and request identity; unchanged text, 160-code-point sides and frozen DTO; frozen request in
the union; reply order and identity; session, store, lock and running thread all identical and not the GUI thread; the GUI
thread refused (`WRONG_THREAD`) on the worker's session; one non-nested read transaction and zero writes on success and
failure; project file, rows and folder unchanged; missing quotation; three anchor mismatches; another revision's anchor
not substituted; four damaged-revision kinds (and a healthy historical quotation still served); four stored-damage kinds;
the overlapping-code distinguishability test; the flag set for no other error and existing `ErrorInfo` values equal;
untyped anchor; no open project; close and reopen; shutdown ordering; existing requests unaffected; the two window tests;
no research text in `ErrorInfo` or logs. A mutation check (flag forced to `False`) fails 9 of them.

## 10. Final gate

`tools\check.py`, run on the final tree: source scan, research baseline, ruff format, ruff check, mypy and import-linter
(8 contracts kept, 0 broken) PASS; pytest 2716 passed, 2 environmental skips (2682 + 34 new); large group 85 passed.
The first full run reported only one failure, `ruff format` on a comment gap in the code block of section 4 of this
document (the gate formats the Python blocks of evidence files); it was fixed and the format check re-run, with no
code or test change in between.

## 11. Requirements for A9.3c2

A9.3c2 owns, and this increment deliberately did not build:

* `_context_seq` and strict latest-request-wins: record the id `_submit` returns, and in the handlers compare against the
  current sequence (and keep the existing generation check, which `_on_reply` already applies before any handler).
* At most one active context request and one replaceable wanted request (coalescing).
* Selection identity: re-check that the selected quotation and its `CpRange` still equal `reply.request` when the reply
  arrives; the reply echoes the request object, so `reply.request.quotation_id` and `.anchor` are the comparison keys.
* Context-page visibility check and project-close invalidation of the page state.
* User-facing Spanish messages. The window's `refusal_text(code, reason, refusal_kind)` does not know `ErrorInfo.integrity`:
  it must use it to choose between "the quotation changed, reload" (`integrity=False`: `REFERENCE_NOT_FOUND`,
  `REVISION_MISMATCH`) and "the project data is damaged" (`integrity=True`), because the codes collide. Also add a
  `messages.BUSY["LoadQuotationContext"]` label (it currently falls back to the generic loading text) and keep the
  geometry test that bounds every busy label's width.
* A historical quotation (`is_current_revision=False`) is a normal success and must be labelled as such, not as an error.
* Never log or display contextual text outside the page that shows it; keep `ErrorInfo` content-free.
