# A9.3b.1 evidence: current-revision metadata lookup

Branch `m1/a9`, built on `8c97641`. Scope: one new read-only repository function
(`repo.get_current_revision_seq`), its use in `app/context.py`, focused tests, one extra breakdown line in the opt-in
`--context` mode of `tools/retrieval_benchmark.py`, and this document. No UI, worker, A9.3a segmentation, `ContextWindow`
or `QuotationContext` DTO, retrieval-filter, schema, migration, dependency or ADR change.

## 1. Verified baseline

* HEAD `8c97641`, branch `m1/a9`, clean working tree, before any repository edit.
* `tools\check.py` run untouched first: source scan, research baseline, ruff format, ruff check, mypy, import-linter
  and pytest all PASS, and the large group PASS with 85 passed. (The normal-group count was not captured from that
  run's output tail; the last reported 2663 passed + 2 environmental skips, and the final gate below counts the group
  again: 2682 = 2663 + 19 new.)
* "Before" benchmark taken on that untouched tree, before any edit (section 8).

## 2. The original unnecessary second revision load

`quotation_context` (A9.3b) loads and verifies the quotation's own revision with `repo.get_revision` (step 3: digest of
the original bytes, text digest, code-point length, record validation, a full text and bytes fetch). Step 8 then called
`repo.get_current_revision(read, document_id)` only to learn `current.seq == revision.seq`. That is a second complete
revision load: fetch the row with its text and original bytes, decode, hash twice, validate. When the quotation's revision
is current it re-reads and re-hashes the very same row; when it is historical it loads and verifies a different, newer
revision whose content has nothing to do with the quotation. Measured in A9.3b: about half of the query time, and the
side effect that damage in a newer revision's content made an intact historical quotation unreadable.

## 3. The new repository helper and its SQL

```python
def get_current_revision_seq(q: Reader, document_id: DocumentId) -> int | None
```

```sql
SELECT MAX(seq) FROM source_revision WHERE document_id = ?
```

How the current revision is identified (inspected, not assumed): `get_current_revision` reads the view

```sql
CREATE VIEW current_revision AS
  SELECT r.* FROM source_revision r
  WHERE r.seq = (SELECT MAX(s.seq) FROM source_revision s WHERE s.document_id = r.document_id)
```

so the current revision of a document is, by definition, its row with the highest `seq`. `source_revision.seq` is
`INTEGER NOT NULL CHECK (seq >= 1)` in a STRICT table with `UNIQUE (document_id, seq)` (and `UNIQUE (id, document_id,
text_sha256)`). The helper is that same `MAX(seq)` (`insert_quotation` already uses the same expression), so the ordering
semantics are identical to the view. It deliberately does not select from the view: the view is `SELECT r.*`, and
SQLite's authorizer reports every column of the table for such a view when the statement is prepared, so the "no content
column is touched" property could not be demonstrated for it. The base-table form can.

* Takes the existing handle (`ReadTransaction` or `WriteTransaction`, via `_reader`); a non-handle is
  `InternalError(STATEMENT_NOT_ALLOWED)`, as for every reader. It opens no transaction, no nested read and executes one
  `SELECT`; it cannot write (`query_only` read transaction).
* Returns `None` when the document has no revision (an aggregate yields one row holding NULL), the integer otherwise.
* A value that is not a positive integer raises `IntegrityError(INVALID_STORED_RECORD, entity_ids=(document_id,),
  detail={"entity": "source_revision", "field": "seq", "reason": "not_integer" | "out_of_range"})`, the same code,
  entity and field/reason tokens that `SourceRevision.validate` produces through `_load` for the full loader. No new
  error code or class. (The STRICT table makes this unreachable in an intact project; it guards a file damaged or built
  outside the application.)
* Never reads `text`, `text_sha256`, `original_bytes`, `original_sha256` or `cp_length`; never builds or validates a
  revision record; never touches another revision's content.

Proof that the statement is metadata only (`test_current_revision_seq_reads_the_sequence_only_and_writes_nothing`): the
recorded statement is run on a separate read-only connection with `sqlite3.set_authorizer`; the set of columns READ is a
subset of `{seq, document_id}`; `EXPLAIN QUERY PLAN` reports a COVERING INDEX; `repo._revision` is replaced by a function
that raises (never called); the project file's SHA-256 is identical afterwards.

## 4. `app/context.py`

Only step 8 changed. The query still opens one read transaction and still checks, in this order: quotation exists;
requested anchor equals the stored one (revision id, hash, range); the quotation's own revision exists and loads (digest
of the original bytes, text digest, length, record validity re-verified by the repository); revision document equals the
quotation's; revision hash equals the stored anchor hash; `end` within the revision; exact stored snapshot equals the
slice. Then `current_seq = repo.get_current_revision_seq(read, quotation.document_id)`; a missing sequence or one below
the quotation's own is `IntegrityError(INVALID_STORED_RECORD, detail={"entity": "document"})` exactly as before, and a
malformed one is the repository error above. Then `context_window` (A9.3a, its own digest check unchanged).
`is_current_revision = (current_seq == revision.seq)`. `QuotationContext`, the signature, `CONTEXT_WIDTH`, Unicode
semantics and historical-revision handling are untouched. The module docstring was updated to describe step 8.

## 5. Exact integrity behavior, before and after

| Situation | A9.3b (before) | A9.3b.1 (after) |
|---|---|---|
| Quotation's own revision damaged (text, text digest, `cp_length`, original digest) | `INVALID_STORED_RECORD`, entity `source_revision` | unchanged |
| Own revision missing | `REFERENCE_NOT_FOUND`, entity `source_revision` | unchanged |
| Document / hash / range / snapshot mismatch of stored data | same codes and precedence | unchanged |
| Valid historical quotation, newer revision intact | success, `is_current_revision` False | unchanged (newer content not loaded at all) |
| Valid historical quotation, newer revision's CONTENT damaged | fails closed (`INVALID_STORED_RECORD`) | succeeds with its own verified text, `is_current_revision` False |
| Damaged newer revision, separate query that needs it (`current_revision_text`, `repo.get_current_revision`) | fails closed | fails closed (unchanged) |
| Own and newer revision both damaged | `INVALID_STORED_RECORD` on the quotation's own revision (step 3 precedes step 8) | unchanged (pinned by a new test) |
| Sequence record missing / inconsistent / malformed | `INVALID_STORED_RECORD` | `INVALID_STORED_RECORD` (document entity, or `source_revision` field `seq`) |
| Text hashes per query (benchmark) | 3 | 2 (the own revision: repository + `context_window`) |
| Revisions fully loaded per query | 2 | 1 |

Nothing is repaired, concealed, re-anchored or substituted. The only difference in what succeeds is the explicitly
authorized one: a newer revision's damaged content no longer invalidates a valid historical quotation merely because its
sequence number is compared.

## 6. Explicitly authorized test expectation change

`test_a_damaged_newer_revision_fails_the_query_closed` of `tests/app/test_app_quotation_context.py` pinned failure when
a newer revision's content was corrupt ("Pinned behaviour: the current revision is read in full ..."). It was replaced by
`test_a_damaged_newer_revision_does_not_block_a_valid_historical_quotation`, parametrized over four kinds of damage (text
with the digest kept, text digest, `cp_length` column, original-bytes digest), asserting:

1. the historical quotation succeeds: own revision id, sequence 1, exact stored text, `anchor` equal to the stored one,
   before and after context equal to the full-segmentation oracle;
2. `is_current_revision is False`;
3. the newer revision's row is byte-for-byte as damaged, the project file digest and all row counts are unchanged (nothing
   repaired, nothing written);
4. `current_revision_text(session, document_id)` and `repo.get_current_revision` still raise
   `IntegrityError(INVALID_STORED_RECORD, entity=source_revision)`.

No other expectation about integrity was weakened. Four existing tests were adjusted only because they described the
removed second load, not because a behavior they protect changed:

* `test_success_uses_exactly_one_read_transaction_and_no_write`: the spy now watches `get_current_revision_seq` (and still
  `get_current_revision`, which must not be called); still 3 repository calls on the one handle, and it additionally pins
  the call sequence and that only the quotation's own revision was requested.
* `test_no_write_can_commit_inside_the_read_snapshot`: the outside writer now interleaves before the sequence lookup
  (same blocked COMMIT, same result).
* `test_the_revision_text_is_hashed_by_the_repository_and_again_by_the_context_engine`: 3 hashes became exactly
  `[text, text]` for the current revision, and exactly `[text, text]` with the newer text never hashed for a historical one.
* The `_watch` helper records the call name.

## 7. Tests

`tests/storage/test_repo.py` (+9): exact highest sequence with revisions inserted out of sequence order (1, 5, 3, 4),
agreement of `get_current_revision_seq` with `get_current_revision(...).seq` for every document, `None` for an unknown
document; one statement only (no nested or second read), authorizer column set, covering index, no record built, no write;
no content verification (a revision with damaged text and damaged original digest is not read, yet `get_current_revision` and
`get_revision` still fail closed for it and the intact revision still loads); malformed values (text, fraction, boolean, 0,
-1) injected at the query boundary become the established `INVALID_STORED_RECORD`; write handle accepted, non-handle refused,
signature `(q, document_id)`.

`tests/app/test_app_quotation_context.py` (net +10, 52 tests): the replaced damaged-newer test (x4); instrumentation test
that makes `repo.get_current_revision` raise and records `repo.get_revision` and `repo._revision` (only the quotation's own
revision is requested and built, for a historical and for a current quotation); damaged quotation-owning revision with an
intact newer revision still fails (x4, rows left as damaged); both revisions damaged reports the quotation's own; failing
sequence lookup (missing, inconsistent, malformed) fails closed only after the own-revision checks and an own-revision
failure still wins. All existing anchor, hash, snapshot, precedence, Unicode, transaction and privacy tests pass unchanged.
Synthetic projects only.

Mutation check (run once, mutant not kept): putting `repo.get_current_revision(...)` back into `context.py` made 9 tests fail
(the four historical-with-damaged-newer cases, the never-loads-another-revision instrumentation, the failing-lookup test, the
single-transaction call-sequence test, the interleaving test and the hash-count test).

## 8. Transaction evidence

* One `with store.read() as read:`; `get_quotation`, `get_revision` and `get_current_revision_seq` all receive that handle,
  confirmed by the spy (1 read, 0 write transactions, nesting depth 1, three calls on one handle, all while it is active).
* Failures (missing quotation, anchor mismatch, damaged revision) also use exactly 1 read and 0 writes.
* `test_no_write_can_commit_inside_the_read_snapshot`: between the quotation read and the sequence read an outside
  connection's `BEGIN IMMEDIATE` + UPDATE + INSERT of a newer revision is blocked at COMMIT by the shared lock; the result is
  one consistent state.
* `test_the_query_does_not_write_and_leaves_the_file_identical`: file digest, row counts and folder listing unchanged.

## 9. Benchmarks (`tools\retrieval_benchmark.py --context`, 5 runs, 20 planned quotations per document per run, first call of each, ms, median of run medians over 100 samples; Python 3.15.2, Windows 11; no thresholds)

Two separate invocations, each building the large synthetic project: BEFORE on the untouched `8c97641` tree before any
edit, AFTER on the final tree. The only tool change is the extra "sequence lookup" line (existing lines unchanged).

| Whole query | main 1.9M current | main 1.9M historical | paragraph 1.0M current | paragraph 1.0M historical |
|---|---|---|---|---|
| before | 192.8 | 192.5 | 103.7 | 103.5 |
| after | 144.8 | 144.8 | 78.4 | 78.3 |
| text hashes per query, before / after | 3 / 2 | 3 / 2 | 3 / 2 | 3 / 2 |
| current revision sequence lookup (after) | 0.14 | 0.15 | 0.18 | 0.17 |

Min..max of the whole query: main current 183.2..258.3 before, 112.3..158.4 after; main historical 182.9..241.1 before,
99.3..194.8 after; paragraph current 97.5..129.6 before, 49.0..93.4 after; paragraph historical 97.4..131.4 before,
63.9..86.5 after.

Caveat on comparability: the machine was slower during the AFTER run. Steps whose code did not change took longer there
(standalone "load + verify quotation revision" 93.2 vs 135.6 ms at 1.9M, 49.3 vs 72.0 ms at 1.0M; one SHA-256 3.6 vs 5.6
ms), so the raw before/after difference of the whole query understates the improvement. Within the AFTER run, the removed
step is still measured standalone ("load + verify current revision": 135.9 ms main current, 135.5 main historical, 72.1
paragraph current, 72.0 paragraph historical); the old query cost is therefore about whole query + that step, roughly
281 / 280 / 151 / 150 ms against the new 145 / 145 / 78 / 78 ms, a reduction of about 48 percent in the same conditions,
which matches removing one of two equal revision loads. The sequence lookup itself is about 0.15 ms. The report JSON files
were written to a scratch folder and are not committed.

## 10. Final gate

`.venv\Scripts\python.exe -I tools\check.py` on the final tree, exit 0:

* source scan PASS, research baseline PASS;
* ruff format PASS (243 files already formatted), ruff check PASS;
* mypy strict PASS (no issues in 186 source files);
* import-linter PASS: 8 contracts kept, 0 broken;
* pytest PASS: 2682 passed, 2 environmental skips, 85 deselected (7 min 57 s) = 2663 baseline + 19 net new (+9 repository,
  +10 application);
* pytest large PASS: 85 passed (11 min 18 s), including the four A9.3b large-document context tests unchanged.

Source files changed are LF, no BOM, and ASCII-only (`repo.py` already contained 12 non-ASCII bytes at HEAD; the diff adds
none). Not run: nothing in the gate was skipped other than the two environmental skips that were already present.

## 11. A9.3c prerequisites (not implemented, unchanged from A9.3b except where noted)

* **Threading.** `ProjectSession` is bound to its creating thread (`WRONG_THREAD`). The query now takes about 80-150 ms on
  the large documents (was about 100-290 ms); A9.3c must still decide where it runs (a worker needs its own read access,
  outside what the session offers today). It must not run on the UI thread for 1.9M code point documents without that
  decision.
* **UI messages.** `ui/messages.py` has no Spanish text for the integrity reasons of this query (`SNAPSHOT_MISMATCH` on a
  stored quotation, `INVALID_STORED_RECORD` of a revision or of the sequence record, `reason=document_id/text_sha256`) or
  for UNAVAILABLE and UNDETERMINED states.
* **Display.** An UNAVAILABLE side is empty text with no edge and must be shown as unavailable; the stale-request
  failure (`ValidationError`) and the damaged-project failures (`IntegrityError`) need different presentation.
* **Remaining cost.** The dominant cost is now the single own-revision load (about 90-135 ms at 1.9M) plus two digest
  passes (about 4-6 ms each). Removing the duplicate digest in `context_window` would change the accepted A9.3a
  contract and remains a separate decision.
