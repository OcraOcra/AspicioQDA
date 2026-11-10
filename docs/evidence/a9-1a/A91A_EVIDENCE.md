# A9.1a evidence: baseline goldens and the shared document-filter reader

Status: **implemented and verified.** Branch `m1/a9`, created from `ab8bc047520c734f9b0e47245cacc9f1360cd12d` (A7.6, branch
`m1/a7`); written 2026-11-10. Scope is the A9.1a increment only: compatibility goldens plus one behaviour-preserving
extraction in `app/document_filters.py`. `app/retrieval.py`, the domain, storage, worker and Qt code are untouched. No schema,
migration, dependency, ADR or MVP-scope change. Synthetic data only. Nothing pushed, merged or rebased.

## 1. Verified baseline
| Check | Result |
|---|---|
| `git rev-parse HEAD` | `ab8bc047520c734f9b0e47245cacc9f1360cd12d` on `m1/a7` |
| `git status --short` | empty |
| `git branch --list m1/a9` | empty (the branch did not exist) |
| Gate on the untouched baseline, `.venv\Scripts\python.exe -I tools\check.py` | exit 0, 8 of 8 steps PASS: **2149 passed, 2 skipped** (the two symbolic-link privilege skips), **61 large passed**, **8 contracts kept** |

`m1/a9` was then created from exactly that commit.

## 2. Golden capture
`tools/a91a_golden.py capture` builds one synthetic project (6 documents with astral characters, a ZWJ sequence and a combining
accent; 9 codes in a hierarchy with a non-codable category and two equal names under different parents; 15 quotations with
several matching codings, a split cluster and a same-range pair; 3 groups, one empty; 4 attributes, one per type, with NFC/NFD,
no-break-space, 28-digit decimal, date and boolean values) and records the **complete DTOs** (every dataclass field, walked
generically) of the unchanged code. It was run against the untouched production code (`git status` showed only the new tool) and
refuses to overwrite an existing golden.

| Item | Value |
|---|---|
| Golden file | `tests/app/golden/a9_1a_baseline.json`, 126,176 bytes, SHA-256 `fd5e8c3397eb1f801d29e5561adc32f48fde2c0ded7b6bbca04825324c0d2dda` |
| Body hash (canonical JSON of `body`) | `6b94f5c55d29a1e7238914418da330218695fed3383469ff9fd3058ffb788709` (pinned in the test) |
| Inputs hash (documents, codes, spans, codings, groups, attributes, filter cases) | `04448ffd5d5557c46aea693dd1ce430745e1898ee02a709db8be5b070a3093fc` (pinned in the test) |
| Captured from | commit `ab8bc047520c734f9b0e47245cacc9f1360cd12d`, tool SHA-256 `bade8d967a83cd7c560860bc09fcef814f2b065a3046e7aa3c00c0b5b0f16f26` |
| Reproducibility | three independent captures (fresh folders, different random ids) are **byte-identical** |

Contents: `filter_documents` for 31 valid filters (7 with an empty result) covering the empty filter, each group, the empty group,
OR of groups with a document in both, text (NFC, NFD, both, no-break space, case and accent differences), numbers (28-digit exact,
its neighbour, decimal), dates, booleans (true, false, missing as three states), "Sin valor" alone and combined, AND across
attributes and with groups, and a selected value nobody holds; 11 typed-error records (unknown group and attribute, five
non-canonical values, wrong criteria type, three domain-construction errors) with class, code, entity labels and detail tokens;
`document_filter_options` and `include_selected`; `retrieve_by_code` for all 9 codes with and without subcodes (each with all matched
codings, depths, paths, views, ranges, snapshots, hashes and the five counts) plus `coded_quotations`; and two damaged
hierarchies (cycle, missing parent) with and without subcodes.

**Determinism notes (found while capturing, not hidden).** The first two captures differed: `DocumentFilter.conditions` are ordered by
attribute *id* (a domain rule), and ids are random. The golden now lists conditions in label order and the tool **asserts** the real
order was ascending by id; quotations with the same range are handled the same way (asserted ascending by id, listed in label order).
Timestamps keep only milliseconds and lists order by (creation time, id), so the builder spaces creations by 3 ms and asserts strictly
increasing creation times of documents, groups and attributes. After these two corrections the captures were identical.
Spot checks against independent hand computation: Raiz with subcodes = 4 direct + 7 subcode-only = 11 quotations, 15 matching
codings, 4 descendant codes; the category `Categoria` has 0 direct and 3 through subcodes.

## 3. The extracted helper (`src/aspicioqda/app/document_filters.py`)
`matching_document_ids(read: Reader, criteria: DocumentFilter) -> FilteredDocuments`:
- reads through a transaction the **caller** opened (a `ReadTransaction`, or the `WriteTransaction` of a command); it never opens,
  commits or ends a transaction and writes nothing, so another read query can apply the filter in its own snapshot (a nested read is
  refused by SQLite: `InternalError(NESTED_TRANSACTION)`);
- keeps every rule of A7.6: unknown group or attribute id is `REFERENCE_NOT_FOUND`, values are checked canonical for their attribute's
  type, stored rows are validated while loading, empty filter returns every document, each match once in list order, groups OR /
  conditions AND / values OR / "Sin valor" = no row, exact canonical equality; batched statements (none per document);
- returns the same `FilteredDocuments` (criteria, ids, total of all documents read in the same transaction);
- the criteria type is checked first, before any statement (shared private `_require_criteria`).

`filter_documents(session, criteria)` keeps its signature and DTO: `_require_criteria`, then `session_store`, then one `store.read()`
around the helper. The filter-options reader was **not** extracted (not needed for this step). **One intended, result-neutral
difference:** the final pure matching loop used to run after the read transaction closed and now runs inside it (CPU only,
microseconds per document); the answer is identical. Diff: 1 production file, +55/-26 lines (see git).

## 4. Before and after
| Comparison | Result |
|---|---|
| Golden tests on the **untouched** code (harness check) | 57 of 57 passed |
| Same golden tests on the **refactored** code | 57 of 57 passed; recomputed body hash equals the pinned one |
| Existing A7.6 app (38), storage (12), domain (64) and Stage 6b retrieval (31) tests, unmodified, with the goldens | 202 passed |
| Seeded defects (ad hoc, in-process, nothing stored): AND changed to OR; result order reversed; last retrieval result dropped | each caught by a golden test; a no-op control passed 57 of 57 |

No existing test was changed, weakened, skipped or regenerated, and no golden value was edited after capture.

## 5. Focused tests
`tests/app/test_app_a91a_goldens.py` (57): the file is the pinned capture, its inputs are the pinned inputs, it is not trivial, and
each section (31 filters, 11 errors, options, 9 codes, damaged hierarchies, the whole body) equals a freshly built world's output.

`tests/app/test_app_document_filters_reader.py` (8): the helper equals `filter_documents` for all 30 golden filter cases; the same typed
errors for six refused criteria; the criteria type is refused with zero statements read; **no read or write transaction is opened inside
a caller's read**; `filter_documents` inside an open read is refused as nested while the helper answers in that snapshot; the caller's
transaction stays open and usable and the store opens normal transactions afterwards; the helper accepts a `WriteTransaction`; helper
and query run the same number of statements.

## 6. Quality gate on the final tree
`.venv\Scripts\python.exe -I tools\check.py`, exit 0, 8 of 8 PASS: source scan, research baseline, ruff format (209 files), ruff check,
mypy strict (165 files), import-linter (**8 contracts kept**, 0 broken), `pytest` **2214 passed, 2 skipped** (baseline 2149: +57 golden,
+8 helper), `pytest large` **61 passed**. No handle-count flake occurred in either gate run.

## 7. Files
New: `tools/a91a_golden.py`, `tests/app/golden/a9_1a_baseline.json`, `tests/app/test_app_a91a_goldens.py`,
`tests/app/test_app_document_filters_reader.py`, this file. Edited: `src/aspicioqda/app/document_filters.py` only.
Regenerating the golden is blocked by the tool (no overwrite) and by the pinned hashes: it would need a visible edit.

## 8. Known limitations
- The golden covers the unfiltered retrieval and the document filter on one synthetic world; it says nothing about filtered retrieval
  (A9.1b and later) and does not cover the large project (the existing Stage 6b and A7.6 large tests remain the guard there).
- Conditions and same-range ties are canonicalized by label after asserting the real order, so the golden does not pin the *ids*
  involved (they are random) but does pin every rule that orders them.
- `ARCHITECTURE.md` section 3 does not yet mention `matching_document_ids`; it is documented in the module and here, and belongs to the
  A9 documentation stage.
- Not claimed: accessibility or native GUI behaviour (no UI code changed, so no smoke test was run).

## 9. Prerequisites for A9.1b
`matching_document_ids` is ready to be called inside `retrieve_by_code`'s read transaction. A9.1b still has to settle the
`RetrievalFilter` type (documents OR, AND groups AND attributes, as approved in the plan), the error precedence (unknown code, then
filter references, then damaged hierarchy) and the filtered-count DTO. The golden test must stay green unchanged, and the hierarchy
check stays global with subcodes.
