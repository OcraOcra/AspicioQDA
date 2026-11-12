# A9.3b evidence: revision-safe quotation context query

Branch `m1/a9`, built on `2ae2486`. Scope: one new application module (`src/aspicioqda/app/context.py`), its tests and an
opt-in `--context` mode of `tools/retrieval_benchmark.py`. No UI, worker, navigation, retrieval-filter, schema,
migration, dependency, ADR or A9.3a Unicode change.

## 1. Verified baseline

* HEAD `2ae2486e37700649fbf0eb9c638ab180ded368fc`, branch `m1/a9`, clean working tree.
* `tools\check.py` run untouched before any repository edit: ruff format and check clean, mypy strict clean,
  8 import contracts kept, 2621 passed + 2 environmental skips, 81 large passed (normal group 8 min 59 s, large group
  12 min 10 s).

## 2. Query signature and DTO

```python
def quotation_context(session: ProjectSession, quotation_id: QuotationId, anchor: CpRange) -> QuotationContext

@dataclass(frozen=True, slots=True)
class QuotationContext:
    quotation_id: QuotationId
    document_id: DocumentId
    revision_id: RevisionId          # the quotation's own revision
    revision_seq: int
    is_current_revision: bool        # revision_seq equals the document's highest sequence, same transaction
    anchor: CpRange                  # the stored anchor (equal to the requested one)
    text: str                        # the stored snapshot, verified equal to the revision's slice
    window: ContextWindow            # the A9.3a value, unchanged: sides, edges, texts, splits, work
    # read-only properties: width, before, after, start_split, end_split (delegate to window)
```

* The session is the established `ProjectSession` (`session_store`, as every other query); no parallel session
  abstraction. The width is fixed: the signature has no width parameter and the query passes `CONTEXT_WIDTH` (160).
* `window` is composed, not copied: `window.anchor is anchor`; an UNAVAILABLE side keeps `edge=None` and `text=""`;
  `SplitStatus` stays tri-state (NOT_SPLIT, SPLIT, UNDETERMINED). No edge coordinate is ever invented.
* The anchor stays a typed `CpRange` across the module boundary. A request that is not a `CpRange` (for example a bare
  integer pair) is `InternalError(INTERNAL, reason=not_an_anchor)`, as in `create_quotation_for_anchor`.

## 3. Integrity validation order (first failure wins; no context text exists before every step passed)

| # | Check | Failure |
|---|---|---|
| 1 | quotation exists | `ValidationError(REFERENCE_NOT_FOUND, entity=quotation)` |
| 2 | requested anchor equals the stored one: revision id, text hash, range (start and end) in that order | `ValidationError(REVISION_MISMATCH, reason=revision_id / text_sha256 / range)` |
| 3 | the quotation's own revision exists and loads; the repository re-verifies original-bytes digest, text digest and code-point length | missing: `IntegrityError(REFERENCE_NOT_FOUND, entity=source_revision)`; damaged: `IntegrityError(INVALID_STORED_RECORD, entity=source_revision, field/reason)` (repository convention) |
| 4 | the revision belongs to the quotation's document | `IntegrityError(REVISION_MISMATCH, reason=document_id)` |
| 5 | revision text hash equals the quotation's stored hash | `IntegrityError(REVISION_MISMATCH, reason=text_sha256)` |
| 6 | `end <= revision.cp_length` | `IntegrityError(RANGE_OUT_OF_BOUNDS, end, cp_length)` |
| 7 | revision slice `[start, end)` equals the stored snapshot | `IntegrityError(SNAPSHOT_MISMATCH)` |
| 8 | current revision of the document read in the same transaction; `is_current_revision = (seq == current seq)` | a damaged or unreadable current revision fails the query closed (`INVALID_STORED_RECORD`) |
| 9 | `context_window(revision.text, stored_anchor, 160)` (re-verifies the digest, A9.3a contract unchanged) | none expected after 1-8 |

Steps 1-2 are the caller's stale or wrong request (`ValidationError`); steps 3-8 are a damaged project
(`IntegrityError`). Errors hold ids and short tokens only. No error code, error class or public error API was added: every
code above exists and is used the same way by `repo.insert_quotation`, `commands._create_quotation` and
`exports.coding_export`.

Never done on failure: no substitution of the current revision, no reconstruction from another snapshot, no offset
adjustment, no normalization, no repair, no write, no logging of text.

## 4. Historical-revision handling

The quotation's own immutable revision (`repo.get_revision` by the anchor's revision id) is authoritative. The newest
revision is read only to learn its sequence number. Tests prove that, with a newer revision present, the context text
comes from the older text (a newer text of different content, and a newer text too short to contain the range, change
nothing but `is_current_revision`), that the newer revision's identity is not accepted for the older quotation (identical
newer text with the same hash is still refused: `reason=revision_id`), and that the flag follows the document's highest
sequence through three revisions and across documents.

Pinned consequence of step 8: because the current revision is loaded through `repo.get_current_revision`, damage in a
*newer* revision makes the query fail closed for an older, intact quotation (`test_a_damaged_newer_revision_fails_the_query_closed`).
It is conservative and needs no new repository API; see section 10.

## 5. Single-transaction evidence

* The code has one `with store.read() as read:` and every repository call (`get_quotation`, `get_revision`,
  `get_current_revision`) receives that handle. The only work after the block is the pure `context_window` call.
* `test_success_uses_exactly_one_read_transaction_and_no_write` and `test_failures_also_use_one_read_transaction_and_no_write`
  (missing quotation, anchor mismatch, damaged revision) wrap `ProjectStore.read` and `ProjectStore.transaction`: exactly 1
  read, 0 write transactions, maximum nesting depth 1, all three repository calls got the same handle while it was open.
  A nested `store.read()` would also be refused by the storage layer.
* `test_no_write_can_commit_inside_the_read_snapshot`: between the quotation read and the current-revision read an outside
  connection tries `BEGIN IMMEDIATE`, an UPDATE of the quotation and an INSERT of a newer revision; its COMMIT is blocked by the
  read transaction's shared lock (rollback journal), the result still says "current, sequence 1", and the file has one
  revision afterwards.
* `test_the_query_does_not_write_and_leaves_the_file_identical`: the SHA-256 of the project file, the table row counts and
  the folder listing are unchanged after three successful queries; every failure test also checks the file digest.

## 6. Synthetic corruption tests (private temporary copies, foreign keys off as an external tool could)

`tests/app/test_app_quotation_context.py`, 42 tests: valid current and older revision; older revision with a newer text of
different content and with a too-short newer text; current flag over three revisions; missing quotation; four anchor
mismatches (revision id, hash, start, end) and a newer revision's id; revision of another document; stored hash differing
from the revision; range outside the revision; tampered snapshot; a snapshot differing only by Unicode normalization;
damaged revision (text with digest kept, digest, `cp_length`, original-bytes digest: all `INVALID_STORED_RECORD`, row left
as damaged, nothing repaired); deleted revision; damaged newer revision.

Precedence tests: unknown quotation beats wrong anchor; revision id, then hash, then range; a wrong anchor is refused
before the revision is even read (a spy on `repo.get_revision` sees no call); with every stored field damaged the order is
document, hash, range, snapshot; a damaged revision beats every comparison of stored data.

Mutation check (run once, mutants not kept): removing the snapshot check, the document check, the range check, the hash
check or the range comparison of the requested anchor, forcing `is_current_revision` to true, and taking the revision
from the current one each made at least one test fail.

## 7. Unicode and unavailable-state results

Astral characters are counted as one code point (offsets and slices checked); combining marks, a ZWJ sequence, regional
indicators and a base plus tilde: contexts equal the oracle built from full `GraphemeBoundaries` segmentation (edges are
always cluster boundaries), quotation ends inside a mark or a joiner report SPLIT with the anchor unchanged. Decomposed and
composed forms of the same letters are returned exactly as stored. A CJK text of 6,000 code points (no safe code point):
both sides UNAVAILABLE with no edge and no text and both splits UNDETERMINED in the middle; at the end of the text one side
UNAVAILABLE and the other AVAILABLE and empty with edge 6000; a ten-character text quoted whole gives two empty AVAILABLE
sides (edges 0 and 10); a quotation near the start has a short before side.

## 8. Large-document measurements

`tests/app/test_app_quotation_context_large.py` (marker `large`, 4 tests, 2 min 13 s): 40 planned quotations per document,
queried against the current revision and, after adding a newer revision to a private copy, as historical quotations. All
equal the full-segmentation oracle and the generator's independent split flags; every side is available.

`python -I tools\retrieval_benchmark.py --context` (5 runs, a fresh copy and session each, 20 planned quotations per
document per run, first call of each quotation, wall clock in milliseconds, medians of the per-run medians over 100
samples; Python 3.15.2, Windows 11; no thresholds):

| Step | main 1.9M current | main 1.9M historical | paragraph 1.0M current | paragraph 1.0M historical |
|---|---|---|---|---|
| whole query | 287.8 | 228.4 | 121.6 | 129.0 |
| load quotation | 0.64 | 0.65 | 0.57 | 0.56 |
| load + verify quotation revision | 128.6 | 108.8 | 55.5 | 57.3 |
| load + verify current revision | 128.5 | 108.8 | 56.1 | 61.2 |
| one SHA-256 of the text | 4.7 | 4.5 | 2.6 | 2.6 |
| slice compare against the snapshot | 0.003 | 0.004 | 0.003 | 0.004 |
| `context_window` incl. its own digest | 7.9 | 6.4 | 4.5 | 4.5 |
| text hashes per query | 3 | 3 | 3 | 3 |

Over all samples the whole query ranged from 180 to 405 ms (main) and 96 to
263 ms (paragraph). The report JSON was written to a scratch folder and is not committed.

Reading: the cost of the query is loading a revision from SQLite (about 110-130 ms for 1.9 M code points, about 55-60 ms
for 1.0 M: fetching the row with the text and the original bytes, decoding it and validating it), done twice. The digest
passes are about 4-5 ms each at 1.9 M. Bounded grapheme segmentation is the small remainder of the 6-8 ms of
`context_window` (its digest alone is about 4.5 ms; segmentation work is at most 12,296 units regardless of length). Nothing
is pathological, so no storage change is proposed here.

## 9. Is hash verification duplicated?

Yes, by design, and nothing was removed or optimized.

* The quotation's revision text is hashed once by the repository while loading (`SourceRevision.validate`, together with the
  original-bytes digest) and once more by `context_window` (the accepted A9.3a integrity contract).
* When the quotation's revision is the current one, `get_current_revision` loads and hashes the same row again: three hashes
  of the same text (`test_the_revision_text_is_hashed_by_the_repository_and_again_by_the_context_engine` pins 3). When it is
  historical the newest text is hashed instead of a repeat: two hashes of the quotation's text and one of the newest (also
  3 per query in the benchmark).
* Hashing is not the dominant cost (about 14 ms of 230-290 ms at 1.9 M code points). The dominant duplicated cost is the
  second full revision load made only to learn the current sequence number.

## 10. Prerequisites and proposals for A9.3c (not implemented)

* **Threading.** `ProjectSession` is bound to its creating thread (`WRONG_THREAD`) and the query takes 100-300 ms on the
  large documents. A9.3c must decide where it runs (a worker needs its own read access, which is outside what the session
  offers today) before any UI calls it; it must not be called from the UI thread for 1.9 M code point documents without that
  decision.
* **Separate proposal, needs approval (repository file):** a read-only `repo.current_seq(read, document_id)` returning
  `MAX(seq)` would remove the second full revision load (roughly half of the query time) without touching any integrity
  check, and would stop damage in an unrelated newer revision from blocking an intact older quotation. It changes
  `storage/repo.py`, so it was not done here. Removing the duplicate digest in `context_window` would change the accepted
  A9.3a contract and is a separate decision.
* **UI messages.** `ui/messages.py` has Spanish text for `REVISION_MISMATCH`, `RANGE_OUT_OF_BOUNDS` and
  `REFERENCE_NOT_FOUND` but none for the integrity reasons of this query (`SNAPSHOT_MISMATCH` on a stored quotation,
  `INVALID_STORED_RECORD` of a revision, `reason=document_id/text_sha256`) or for UNAVAILABLE and UNDETERMINED states.
* **Display.** An UNAVAILABLE side is empty text with no edge; the UI must say so rather than show nothing. The stale-request
  failure (`ValidationError`, steps 1-2) and the damaged-project failures (`IntegrityError`) need different presentation.

## 11. Final gate

`tools\check.py` after all changes: source scan, research baseline, ruff format, ruff check, mypy strict (186 files),
import-linter (8 contracts kept, 0 broken), pytest 2663 passed + 2 environmental skips (2621 + 42 new), large group 85
passed (81 + 4 new). Source files are ASCII only (non-ASCII test text uses escapes), LF line endings, no BOM.
