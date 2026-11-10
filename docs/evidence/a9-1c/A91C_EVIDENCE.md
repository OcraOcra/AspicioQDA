# A9.1c evidence: filtered code retrieval and the independent SQL oracle

Status: **implemented and verified.** Branch `m1/a9`, on `9fb2c53d3d26a4bc52e2697d0b5683c9e91be427` (A9.1b); written 2026-11-10.
Scope is A9.1c only: `retrieve_filtered` and `FilteredRetrieval` in `app/retrieval.py`, plus the oracle tests. No worker, Qt, storage,
domain, schema, migration, dependency, ADR or MVP-scope change; no golden change; no context preview, no A9.2 or later work, no
large-project campaign or benchmark (reserved for A9.1d). Synthetic data only. Nothing pushed, merged or rebased.

## 1. Verified baseline
| Check | Result |
|---|---|
| `git rev-parse HEAD`, branch | `9fb2c53d3d26a4bc52e2697d0b5683c9e91be427` on `m1/a9` |
| `git status --short` | empty |
| Gate on the untouched baseline (waited to the end before any repository edit) | exit 0, 8 of 8 PASS: **2288 passed, 2 skipped** (the two symbolic-link privilege skips), **61 large passed**, **8 contracts kept**; ruff format 213 files, mypy 167 files |

## 2. The production change (`src/aspicioqda/app/retrieval.py`, +131/-7)
- One private core `_retrieve(session, code_id, include_subcodes, criteria | None)` does everything inside **one `store.read()`**;
  `retrieve_by_code` is `_retrieve(..., None).retrieval` and keeps its signature, result and errors (the A9.1a goldens are unchanged and
  pass; the 31 Stage 6b tests and the UI retrieval tests pass unmodified).
- `retrieve_filtered(session, code_id, include_subcodes, criteria: RetrievalFilter) -> FilteredRetrieval`.
- `_scope(read, criteria)`: checks that every selected document exists (the first unknown id in id order is `REFERENCE_NOT_FOUND`,
  `entity=document`), then calls `matching_document_ids(read, criteria.documents)` (A9.1a) for groups, attributes and values, and
  intersects its answer with the selected documents (an empty selection restricts nothing). No second transaction is opened, nothing is
  ignored or pruned, and the group and attribute rules are not re-implemented.
- The quotations of the unfiltered retrieval are loaded as before, counted, and then filtered by document, so the kept ones are an
  **ordered subsequence** of the unfiltered result; only the kept quotations get their codings read.

## 3. Contracts
`FilteredRetrieval` (frozen, slotted): `criteria: RetrievalFilter`, `retrieval: CodeRetrieval`, `documents_in_scope`, `documents_total`,
`documents_with_results`, `unfiltered_total_quotations`.
| Field | Meaning |
|---|---|
| `retrieval` | the `CodeRetrieval` of the kept quotations: `direct_quotations`, `subcode_only_quotations`, `total_quotations`, `matching_codings` keep their A9 definitions over the kept quotations; `descendant_codes` does not depend on the filter; each quotation once with every matching coding, all of its codings in the view, paths, depths and order as before |
| `documents_in_scope` | documents that pass the filter (every document for an empty filter) |
| `documents_total` | documents in the project, same transaction |
| `documents_with_results` | distinct documents holding a returned quotation |
| `unfiltered_total_quotations` | `total_quotations` of the same code and toggle with no filter, same transaction |
An empty filter returns the very `CodeRetrieval` of `retrieve_by_code`; a filter matching no document, or documents without matching
quotations, is a valid empty result (tested: empty group, a document without citas, a selected value nobody holds, a category).

## 4. Error behaviour and order
Inside the one read: (1) unknown code, `REFERENCE_NOT_FOUND` `entity=code`; (2) unknown selected document (`entity=document`), then the
`filter_documents` rules: unknown group or attribute `REFERENCE_NOT_FOUND`, a value not canonical for its attribute's type
`CONSTRAINT_VIOLATION` carrying the attribute id and a reason token; (3) with subcodes, a damaged hierarchy, `IntegrityError`
(`code_hierarchy`, at most 20 ids). Criteria that are not a `RetrievalFilter` are refused first, before anything is read
(`CONSTRAINT_VIOLATION`, `field=retrieval_filter`, `reason=criteria_type`; tested for `None`, a `DocumentFilter`, text, `{}`, `object()`,
`frozenset()`). Tested for all five damaged-hierarchy shapes of Stage 6b (two-cycle, three-cycle, cycle below a category, missing
parent, orphan subtree) with a filter: with subcodes every selected code, even one far from the damage, is refused, rows and file bytes
unchanged; without subcodes the damaged hierarchy is not read and every code's filtered result still equals the oracle. The three-way
precedence is tested on a damaged project (bad code beats bad filter beats damaged hierarchy; a bad filter is refused with and without
subcodes).

## 5. The independent SQL oracle (`tests/app/test_app_retrieval_filters.py`, 42 tests)
Expectations come from raw read-only `sqlite3`: a recursive CTE for the descendants; `IN` for selected documents; `EXISTS` for groups;
`EXISTS ... OR NOT EXISTS` per attribute condition; the quotation order by `ORDER BY` on the stored columns; counts by `count(*)`. It does
not import or call `matching_document_ids`, `matches`, `passes` or the retrieval's result building (the world is built through the
application commands as setup). Each comparison checks quotation ids and their **order**, the matching coding ids per quotation, that every
coding of each returned quotation (matching or not) is in its view, `total`, `direct`, `subcode_only`, `matching_codings`,
`descendant_codes`, `documents_in_scope`, `documents_total`, `documents_with_results`, `unfiltered_total_quotations`, and the
**subsequence property** against `retrieve_by_code` (full object equality of every kept `RetrievedQuotation`).

World: the A9.1a synthetic project extended with 4 documents (12 quotations with seeded, possibly several codings; the non-codable
category is never applied), 2 seeded overlapping groups and seeded attribute values: 10 documents, 5 groups (one empty), 4 attributes (text,
number, date, boolean), 9 codes in a hierarchy.
| Run | Count |
|---|---|
| Systematic: every code (9) x subcodes off/on x 8 filters | 144 |
| Seeded campaign, **seed 20261111** | **420** random combinations (code, toggle, document subset, groups, attribute conditions) |
| Chunk-boundary runs (`QUERY_CHUNK` 1, 2, 3, 5), 25 seeded cases each, compared with the unchunked result and the oracle | 100 |
Actual coverage of the 420 (all asserted as minimums in the test): 222 non-empty and 198 empty results; subcodes on 208 / off 212; selected
document subsets 184; groups selected 165 (overlapping groups 126); attribute conditions 288 (two or more 115); documents and groups and
attributes together 52; "Sin valor" selected 140; boolean false 39 / true 43; decimals 116; dates 109; NFC 42 / NFD 39 selected;
no-break-space and trailing-space text 59; **selected values that no document holds 159**; results with a quotation carrying several matching
codings 23; subcode-only results 35; filters that removed something 344; documents in scope without any result 234. The project file hash
is identical before and after the 420 runs and `check_full` is clean and complete afterwards.

## 6. Golden compatibility and regression
The A9.1a golden JSON is unchanged (SHA-256 `fd5e8c3397eb1f801d29e5561adc32f48fde2c0ded7b6bbca04825324c0d2dda`, body hash pin intact) and
its 57 tests pass. A targeted run of the goldens, the helper tests, the A7.6 app, storage and domain tests, the Stage 6b retrieval tests
(including the large-project one) and the UI retrieval and code-tree integrity tests: **316 passed**, none modified. No existing
expectation was changed, weakened, skipped or regenerated.
**Seeded-defect check on the production code** (ad hoc; a script mutated `retrieval.py`, ran the new tests and restored it, verified by
hash): documents combined by OR instead of AND, the unfiltered total taken after filtering, `documents_with_results` counting the scope, an
inverted scope, the document existence check removed, the group and attribute filter ignored, the hierarchy checked before the filter, and
`descendant_codes` made filter-dependent: **8 of 8 caught**. (Dropping the `matched_rows` re-filter is behaviour-neutral, because results are
built only for kept quotations, so it is not a test target; it keeps the rows consistent with the kept set.)

## 7. Transaction, consistency and batching evidence
- **One read transaction:** a spy on the store shows exactly one `read` and no write transaction for a filtered retrieval (and one read for
  the unfiltered one); a write transaction would raise in the test.
- **No interleaving:** an outside connection tries to commit a change to a group while the retrieval is between computing the scope and
  reading the codings: it is blocked, so scope, quotations and counts come from one snapshot.
- **Batching:** results are identical for `QUERY_CHUNK` 1, 2, 3 and 5 and equal the oracle across the boundaries.
- **No N+1:** with one batch holding the ids, adding 20 documents without citas and then 20 more with citas leaves the number of repository
  statements unchanged (the same count at 6, 26 and 46 documents). The count is **not constant in general**: with `QUERY_CHUNK = 2` adding
  documents without citas leaves it unchanged and adding quotations increases it (more batches).
- Nothing is written: the project file hash and the rows of document, quotation, coding, code, membership and value tables are identical
  after filtered retrievals for every code and toggle; `check_full` is clean.

## 8. Quality gate on the final tree
`.venv\Scripts\python.exe -I tools\check.py`, exit 0, 8 of 8 PASS: source scan, research baseline, ruff format (214 files), ruff check, mypy
strict (168 files), import-linter (**8 contracts kept**, 0 broken), `pytest` **2330 passed, 2 skipped** (baseline 2288: +42), `pytest large`
**61 passed**. Both changed files are ASCII with LF line endings.

**A failed gate run, reported:** the first complete gate on this tree failed at `ruff check` (two docstring lines of `retrieval.py` over 120
characters); all tests passed in that run (2330 and 61). I had re-linted only the test file after the first lint output, so the docstring
slipped through. The paragraph was rewrapped (text unchanged), ruff format, ruff check and mypy were re-run exactly as the gate runs them, and the
**entire** gate was run again on the final tree: the result above.

## 9. Files
Changed: `src/aspicioqda/app/retrieval.py` (SHA-256 `62a521e5fa7d48885ec49ffada633b3dbb6235db7fc0958bdc779e0fa43c1aea`). New:
`tests/app/test_app_retrieval_filters.py` (SHA-256 `7d50339cf84424421168aad46de5d441a1d4e2be952b8521327a91d593d4eab1`, 911 lines, reuses the unchanged
`tools/a91a_golden.py` world builder), this file.

## 10. Known limitations
- The retrieval still loads every quotation of the code (to count `unfiltered_total_quotations` and to filter), so the cost grows with the
  unfiltered result, not the filtered one; only the kept quotations get their codings read. No optimization was made (none was measured);
  A9.1d measures it on the large project.
- The oracle campaign runs on a 10-document world; the 300-document, 5,404-quotation project belongs to A9.1d.
- `ARCHITECTURE.md` and `UX_WORKFLOWS.md` still describe the retrieval filter as not implemented; they change with the UI (A9.2) and the A9 closeout.
- No query yet returns the options a retrieval-filter dialog needs (documents plus `DocumentFilterOptions` in one read); that is A9.2.

## 11. Prerequisites for A9.1d
1. Large-project oracle campaign (at least 150 seeded combinations) on the pinned A7 large project (300 documents, 40 groups, 21 attributes,
   5,404 quotations), same oracle, no reuse of production filter code.
2. Measurements, five runs on fresh copies, no thresholds: unfiltered against filtered retrieval for a root with subcodes, a leaf, group-only,
   attribute-only, combined and zero-result filters; report whether loading all quotations before filtering matters.
3. Closeout evidence listing what is implemented, deferred (UI, preview, tabs, export, comparison) and the carried risks.
4. Decide whether `ARCHITECTURE.md` gets the A9.1 application contracts now or with A9.2.
