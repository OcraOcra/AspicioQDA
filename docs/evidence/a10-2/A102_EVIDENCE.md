# AspicioQDA Increment A10.2 Evidence Record

Status: **Implemented and verified by implementer (uncommitted, awaiting independent audit and owner acceptance).**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Child worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a10-2` |
| Branch | `OcraOcra/a10-2` (branched directly from `OcraOcra/a10-1`) |
| Base commit (`git rev-parse --short HEAD`) | `bf1e0a5` (`feat(search): add pure domain search model, Unicode folding view, and KWIC engine (A10.1)`) |
| Working tree at start (`git status --short`) | Clean (empty) |
| Committed HEAD at completion | `bf1e0a5` (zero commits created; all A10.2 changes left uncommitted) |
| Runtime | Python 3.15.1 (`.venv`, isolated mode `-I`, offline install from `C:\Users\marco\Projects\AspicioQDA\.wheelhouse`) / SQLite 3.53.4 / `unicodedata` 17.0.0 |
| Layering / Scope | 100% Qt-free, schema-v3-only; zero changes to `domain/`, `text/`, `ui/`, `interchange/`, `storage/schema.py`, `storage/migrations.py`, `storage/integrity.py`, `tools/`, `pyproject.toml`, `tests/app/golden/`, or any topic doc/ADR |

## 2. Scope, Changes, and Design Decisions

Increment `A10.2` implements the storage batch current-revision readers, the bounded session-owned LRU folded-view cache, and the Qt-free application full-corpus search & KWIC query service for Milestone `A10`, strictly following `CLAUDE.md`, `ADR-002`, `ADR-003`, `ADR-004`, `ADR-005`, `ARCHITECTURE.md` §7, `DATA_MODEL.md` §3/§8, `PRIVACY_SECURITY.md` P3, and `ROADMAP.md` M5.

### 2.1 Storage Batch Current-Revision Readers (`src/aspicioqda/storage/repo.py`)
- Added frozen, slotted DTOs `CurrentRevisionMeta(document_id, revision_id, seq, text_sha256, cp_length)` and `CurrentRevisionTextRow(document_id, revision_id, seq, text, text_sha256, cp_length)`.
- Added `list_current_revision_metas(q, document_ids, *, chunk=None) -> dict[DocumentId, CurrentRevisionMeta]`:
  - Validates the transaction handle (`_reader(q)`), chunks distinct document IDs via `_chunked(document_ids, chunk)` (`QUERY_CHUNK = 400`), handles empty input (`{}` with zero SQL queries) and duplicate IDs cleanly.
  - Queries `SELECT document_id, id, seq, text_sha256, cp_length FROM current_revision WHERE document_id IN (...)` — verified via SQLite `EXPLAIN` VDBE `Column` opcodes and `set_authorizer` to never read `text` or `original_bytes`.
  - Validates canonical UUIDs (`document_id`, `id`), non-`bool` integer `seq >= 1`, 64-char lowercase hex `text_sha256`, non-`bool` integer `cp_length >= 0`, and absence of duplicate `document_id` rows; fails closed with content-free `IntegrityError(ErrorCode.INVALID_STORED_RECORD, ...)`.
- Added `list_current_revision_texts(q, document_ids, *, chunk=None) -> dict[DocumentId, CurrentRevisionTextRow]`:
  - Uses the same `_reader(q)` and `_chunked(document_ids, chunk)` (`QUERY_CHUNK = 400`) contract.
  - Queries `SELECT document_id, id, seq, text, text_sha256, cp_length FROM current_revision WHERE document_id IN (...)` — verified via SQLite `EXPLAIN` and `set_authorizer` to never read `original_bytes`.
  - Re-verifies every metadata field plus `type(text) is str`, `"\x00" not in text`, strict UTF-8 encoding (`text.encode("utf-8")`, rejecting any lone surrogate `0xD800..0xDFFF`), `len(text) == cp_length`, and `sha256_bytes(encoded) == text_sha256` using the single repository digest helper `aspicioqda.domain.digests.sha256_bytes` (preserving `tests/unit/test_digests.py::test_hashlib_is_used_in_one_place_only`); fails closed with content-free `IntegrityError(ErrorCode.INVALID_STORED_RECORD, ...)`.
- Zero repository mutators added; `tests/storage/test_repo.py::test_revisions_cannot_be_changed_through_the_repository` passes unmodified.

### 2.2 Bounded Session-Owned LRU Cache (`src/aspicioqda/app/session.py`)
- Added `MAX_SEARCH_CACHE_CP: Final = 16_000_000`, type alias `SearchCacheKey = tuple[RevisionId, str, bool, bool]`, and slotted `SearchViewCache` backed by `collections.OrderedDict`:
  - Keyed by `(revision_id, text_sha256, ignore_case, ignore_diacritics)` storing `FoldedRevisionView`.
  - Entry cost = `max(view.cp_length, len(view.folded_text))` (accounting for 1-to-many casefold expansions such as `U+00DF` -> `"ss"`).
  - `.get(key)` returns `FoldedRevisionView | None` and promotes hits to MRU.
  - `.put(key, view)` skips caching when `cost > max_cp` without evicting existing entries; otherwise inserts/updates and evicts LRU entries until `total_cp <= max_cp`.
  - `.clear()` drops all entries and resets `total_cp = 0`.
- Initialized in `ProjectSession.__init__` and cleared unconditionally in `ProjectSession.close()` before closing the store and releasing the lock.
- Exposed internal helper `session_search_cache(session: ProjectSession) -> SearchViewCache` guarded by `session_store(session)` (identical type, owner-thread, and open checks).

### 2.3 Application Full-Corpus Search & KWIC Service (`src/aspicioqda/app/search.py`)
- Frozen, slotted DTOs: `SearchHit`, `DocumentHitCount`, `SearchResults`.
- `search_documents(session, query, *, criteria=EMPTY_RETRIEVAL_FILTER, limit=DEFAULT_SEARCH_LIMIT, offset=0) -> SearchResults`:
  1. Pre-transaction checks (opening zero DB transactions on failure): validates `session` (`session_store` and `session_search_cache`), `type(query) is SearchQuery`, `type(criteria) is RetrievalFilter`, `check_search_page(limit, offset)`, and `fold_query_text(query.text, ignore_case=query.ignore_case, ignore_diacritics=query.ignore_diacritics)` (failing fast on `folds_empty`).
  2. Opens exactly **one** `store.read()` transaction (`PRAGMA query_only`, zero write transactions).
  3. Validates document scope inside the same snapshot matching `app/retrieval.py` error precedence: reads `all_docs = repo.list_documents(read)` (`created_at, id` order), checks every ID in `sorted(criteria.document_ids)` (`REFERENCE_NOT_FOUND`, `entity="document"`), runs `matching_document_ids(read, criteria.documents)` (groups, attributes, canonical values, `"Sin valor"`), and intersects while preserving `all_docs` order (`scoped_docs`).
  4. Reads `metas = repo.list_current_revision_metas(read, scoped_ids)`; fails closed with `IntegrityError(INVALID_STORED_RECORD, detail={"entity": "document", "reason": "missing_current_revision"})` if any scoped document lacks a current revision.
  5. Partitions `scoped_docs` into cache hits (verifying `revision_id`, `text_sha256`, `cp_length`, `ignore_case`, and `ignore_diacritics`) vs cache misses.
  6. For cache misses only, reads `text_rows = repo.list_current_revision_texts(read, miss_doc_ids)` inside the same read transaction, closes the read snapshot, verifies each miss against `meta` (failing closed on missing row or `meta_text_mismatch`), builds `FoldedRevisionView` via `build_search_view(...)`, and populates `cache.put(key, view)`.
  7. Scans every document in `scoped_docs` order tracking `remaining_skip` and `remaining_take`, calling `search_revision(view, query, skip=remaining_skip, take=remaining_take)` so documents outside the requested page still contribute exact `total_hits` and `document_counts` with `take=0` and zero grapheme/KWIC overhead.
  8. Returns immutable `SearchResults` with `returned_hits = len(hits)` and `truncated = (offset + returned_hits) < total_hits`.
- Zero `sqlite3`, `PySide6`, `regex`, or `tempfile` imports; all errors are content-free.

### 2.4 Test Coverage and Independent Oracles
- `tests/storage/test_repo_search.py` (22 tests): empty/duplicate/unknown IDs, `chunk=2` and 450-doc chunking across `QUERY_CHUNK = 400`, out-of-order historical-revision exclusion (`seq=1/2/3`), SQLite `EXPLAIN` VDBE + `set_authorizer` column proofs, tampered digest / `cp_length` / malformed metadata / non-text / NUL / lone surrogate / duplicate current-revision fail-closed `IntegrityError`, handle and chunk guards, and content-free privacy checks.
- `tests/app/test_app_search.py` (14 tests): independent read-only `sqlite3` + Python token-based brute-force oracle across **120 seeded combinations** (`ORACLE_SEED = 20261203`) of query flags and `RetrievalFilter` criteria (documents, groups, typed attributes, `"Sin valor"`, NFC vs NFD, empty scope), single-read / zero-write spy, historical revision exclusion, pagination invariance across multiple page sizes + `offset >= total_hits` + `context_window_verified` lazy spy, session cache hit/miss and mode separation, LRU eviction & oversized skip (including 1-to-many expansion cost), clear-on-close + thread/type guards, corrupted cache `cp_length` reload, `app/retrieval.py`-aligned error precedence, fail-closed missing/mismatched revision checks, privacy sentinels, and import hygiene.
- `tests/app/test_app_search_large.py` (3 `@pytest.mark.large` tests): cold vs warm latency benchmarks and independent oracle parity on both `build_large_project()` (~2.9M CP, 3 docs) and a 450-document synthetic corpus crossing `QUERY_CHUNK = 400` with `RetrievalFilter` scope.

## 3. Large-Corpus Latency Measurements (`ARCHITECTURE.md` §7 & `ROADMAP.md` M5)

Measured via:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I -m pytest tests/app/test_app_search_large.py -s -v --tb=short
```
Result: **3 passed in 86.55s (0:01:26)** (including one-time large-project fixture build).

### 3.1 `build_large_project()` (~2,900,561 CP across 3 documents; `limit=500`)

| Query (`ignore_case=True, ignore_diacritics=True`) | Cold / Warm | Latency | Total Hits | Returned | Truncated | Notes |
|---|---|---:|---:|---:|---|---|
| `"educacion"` | **Cold** | **1413.8 ms** | 3,796 | 500 | `True` | Loads 2.9M CP, verifies SHA-256, builds & caches 3 views (`cache_cp=2,900,561`) |
| `"educacion"` | **Warm** (repeat) | **689.3 ms** | 3,796 | 500 | `True` | 0 text rows read; identical result |
| `"educacion"` | **Warm** | **729.3 ms** | 3,796 | 500 | `True` | Verified against canonical text & independent oracle |
| `"comunicacion"` | **Warm** | **702.9 ms** | 3,726 | 500 | `True` | Verified against canonical text & independent oracle |
| `"cafe"` | **Warm** | **692.4 ms** | 3,839 | 500 | `True` | Verified against canonical text & independent oracle |
| `"linguistica"` | **Warm** | **723.1 ms** | 3,674 | 500 | `True` | Verified against canonical text & independent oracle |
| `"trabajo"` | **Warm** | **691.3 ms** | 3,701 | 500 | `True` | Verified against canonical text & independent oracle |
| `"en"` (high-frequency, page 0) | **Cold** | **1434.0 ms** | 35,296 | 500 | `True` | Fresh session; exact total count across all 35,296 hits |
| `"en"` (high-frequency, page 1, `offset=500`) | **Warm** | **721.0 ms** | 35,296 | 500 | `True` | Exact non-overlapping page 2; `offset=35296` returns 0 hits, `truncated=False` |

### 3.2 450-Document Synthetic Corpus (crossing `QUERY_CHUNK = 400`, with `RetrievalFilter`)

| Workload | Cold / Warm | Latency | Scoped Docs | Hits | SQL `current_revision` Chunks |
|---|---|---:|---:|---:|---|
| `"educacion"` (full corpus) | **Cold** | **93.2 ms** | 450 / 450 | 450 | Meta `[400, 50]` + Text `[400, 50]` |
| `"educacion"` (full corpus) | **Warm** | **77.4 ms** | 450 / 450 | 450 | Meta `[400, 50]` only (0 text chunks) |
| `"cafe"` (group + attribute + `"Sin valor"`) | **Warm** | **36.0 ms** | 156 / 450 | 53 | Exact parity with independent SQLite oracle |

### 3.3 Assessment for `ARCHITECTURE.md` §7 / `ROADMAP.md` M5 (FTS5 Decision)
- **Conclusion: In-memory cached scan is sufficient; SQLite FTS5 is NOT needed.**
- On the 450-document corpus crossing `QUERY_CHUNK = 400`, cold scan takes **93.2 ms**, warm scan **77.4 ms**, and scoped warm scan **36.0 ms**.
- On the extreme 2.9M-CP stress corpus, cold view construction (SQLite read + SHA-256 verification + Unicode folding for 2.9M CP) adds **~725 ms** once per session per folding mode. Subsequent warm searches scan up to **35,296 hits** in **~30 ms** of substring matching plus **~690 ms** for materializing **500** full grapheme-aligned KWIC windows (running asynchronously off the GUI thread in `SessionWorker`, and scaling linearly with `limit`). Because FTS5 cannot replace exact Unicode grapheme-aligned KWIC extraction or arbitrary substring/NFD-safe `CpRange` mapping, adding an FTS5 index and schema migration is unnecessary for MVP `A10`.

## 4. Verification Commands and Exact Results

### 4.1 Focused Storage, App, Golden, Digest, and Meta Verification
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I -m pytest tests/storage/test_repo.py tests/storage/test_repo_search.py tests/app/test_app_search.py tests/app/test_app_a91a_goldens.py tests/meta/ -q --tb=short
```
Result: **184 passed in 20.85s** (exit code 0; `tests/app/test_app_a91a_goldens.py` and `tests/storage/test_repo.py` passed completely untouched).

```powershell
.venv\Scripts\python.exe -I -m pytest tests/unit/test_digests.py tests/storage/test_repo.py tests/storage/test_repo_search.py -q --tb=short
```
Result: **60 passed in 3.59s** (exit code 0).

### 4.2 Full Quality Gate (`tools/check.py`)
Command executed from `C:\Users\marco\orca\workspaces\AspicioQDA\a10-2` with Windows `MAX_PATH`-safe temp variables:
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I tools\check.py
```

Exit code: **0** (**8/8 PASS**):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `305 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 223 source files` |
| `import-linter` | **PASS** | `Analyzed 110 files, 625 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3527 passed, 5 skipped, 88 deselected in 518.74s (0:08:38)` |
| `pytest large` (`-m large`) | **PASS** | `88 passed, 3532 deselected in 464.67s (0:07:44)` |

The 5 skipped tests in `pytest` are the same pre-existing environmental/platform skips as prior baselines (`test_location.py:285`, `test_locking.py:392` symlink privilege; `test_ui_a93c32_modal_focus.py:329,348` and `test_ui_a93c3_geometry.py:289` native Windows platform guards).

Raw summary output:
```text
== summary
PASS  source scan
PASS  research baseline
PASS  ruff format
PASS  ruff check
PASS  mypy
PASS  import-linter
PASS  pytest
PASS  pytest large
```

## 5. File Inventory (`git status --short -uall`)

Modified tracked files (2):
- `src/aspicioqda/app/session.py`
- `src/aspicioqda/storage/repo.py`

New untracked files (5):
- `docs/evidence/a10-2/A102_EVIDENCE.md`
- `src/aspicioqda/app/search.py`
- `tests/app/test_app_search.py`
- `tests/app/test_app_search_large.py`
- `tests/storage/test_repo_search.py`

Total: **7 files** (all uncommitted; zero untracked temp artifacts; zero changes outside the authorized A10.2 file list).

## 6. Known Limitations and Next Increment (`A10.3`)

- **Cache budget bound (`MAX_SEARCH_CACHE_CP = 16_000_000`):** Revisions whose `max(cp_length, len(folded_text))` exceeds the session cache budget are still searched accurately without caching, and corpora exceeding 16M CP across active folding modes evict LRU views cleanly.
- **Per-query KWIC extraction cost at `limit=500`:** Materializing 500 grapheme-aligned KWIC windows dominates warm latency on very large documents (~690 ms for 500 hits on the 2.9M-CP corpus). Calling `search_documents` on `SessionWorker` (A10.3) keeps the UI thread responsive; smaller UI page sizes (if desired) reduce warm latency proportionally.
- **Native Windows UI run:** Not executed separately because `A10.2` adds zero Qt or UI changes (`tests/ui` ran under headless `offscreen` as part of `tools/check.py`).
- **Explicitly deferred to `A10.3`:** Search & KWIC UI tab in `center_tabs`, `SessionWorker` async search request + strict latest-request-wins freshness, `RetrievalFilter` dialog reuse for search scope, jumping from a KWIC hit to the exact `CpRange` in the document viewer, and optional export integration.
