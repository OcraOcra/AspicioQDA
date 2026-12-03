# AspicioQDA Increment A10.1 Evidence Record

Status: **Implemented and verified by implementer (uncommitted, awaiting independent audit and owner acceptance).**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a10-1` |
| Branch | `OcraOcra/a10-1` (branched directly from `OcraOcra/m4-docs-close`) |
| Base commit (`git rev-parse --short HEAD`) | `cfd4647` |
| Working tree at start (`git status --short`) | Clean (empty) |
| Committed HEAD at completion | `cfd4647` (zero commits created; all A10.1 changes left uncommitted) |
| Runtime | Python 3.15.1 (`.venv`, isolated mode `-I`, offline install from local wheelhouse) / SQLite 3.53.4 / `unicodedata` 17.0.0 |
| Layering / Scope | 100% Qt-free, 100% SQLite-free, zero `regex` imports outside `text/graphemes.py`; zero changes to `storage/`, `app/`, `interchange/`, `ui/`, `tools/`, `pyproject.toml`, baseline manifests, or topic docs |

## 2. Scope, Changes, and Design Decisions

Increment `A10.1` implements the pure domain search model, Unicode folding view, and single-revision KWIC search engine for Milestone `A10` (Search & KWIC), strictly following `CLAUDE.md`, `ADR-002`, `ADR-003`, `UNICODE_CONTRACT.md` §6, and `PRIVACY_SECURITY.md` P3.

### 2.1 Pure Domain Search Model (`src/aspicioqda/domain/search.py`)
- Imports stdlib (`dataclasses`, `typing`) and `aspicioqda.domain.errors` only.
- Exported constants:
  - `MAX_QUERY_CODE_POINTS = 500`
  - `MIN_KWIC_WIDTH = 20`
  - `DEFAULT_KWIC_WIDTH = 60`
  - `MAX_KWIC_WIDTH = 160`
  - `DEFAULT_SEARCH_LIMIT = 500`
  - `MAX_SEARCH_LIMIT = 2_000`
- `check_search_query(text: str) -> None`:
  - Rejects non-`str` (`INVALID_TEXT_VALUE`, `reason="not_text"`), `""` (`CONSTRAINT_VIOLATION`, `reason="empty"`), `U+0000` (`INVALID_TEXT_VALUE`, `reason="nul_character"`), lone surrogates `0xD800..0xDFFF` (`INVALID_TEXT_VALUE`, `reason="lone_surrogate"`), whitespace-only strings (`all(c.isspace() for c in text)`, `CONSTRAINT_VIOLATION`, `reason="blank"`), and queries longer than 500 Unicode code points (`VALUE_TOO_LARGE`, `reason="too_long"`).
  - Never trims surrounding whitespace or normalizes NFC/NFD spellings.
- `check_search_page(limit: int, offset: int) -> None`:
  - Enforces exact non-`bool` `int` types (`reason="not_int"`), `1 <= limit <= MAX_SEARCH_LIMIT` (`reason="out_of_range"`), and `offset >= 0` (`reason="negative"`) with `ValidationError(ErrorCode.CONSTRAINT_VIOLATION, ...)`.
- `SearchQuery` (`@dataclass(frozen=True, slots=True)`):
  - Fields: `text: str`, `ignore_case: bool = True`, `ignore_diacritics: bool = True`, `whole_word: bool = False`, `kwic_width: int = DEFAULT_KWIC_WIDTH`.
  - Validates `text` via `check_search_query`, exact `bool` types for all three flags, and exact non-`bool` `int` within `[MIN_KWIC_WIDTH, MAX_KWIC_WIDTH]` for `kwic_width`.
- Every error is strictly content-free (field and reason tokens only, never query text).

### 2.2 Verified Context Window Helper (`src/aspicioqda/text/context.py`)
- Extracted `context_window_verified(text, anchor, width=CONTEXT_WIDTH, cap=LOCATE_CAP) -> ContextWindow` performing all parameter (`width`, `cap`) and anchor bounds (`PositionOutOfRangeError`) checks plus bounded grapheme-aligned extraction, assuming the caller already verified `sha256_text(text) == anchor.text_sha256` once for the revision.
- `context_window(...)` keeps identical validation order, computes `sha256_text(text)` and checks `RevisionMismatchError`, then delegates directly to `context_window_verified(...)` with zero behavior change.

### 2.3 Unicode Folding & Single-Revision KWIC Engine (`src/aspicioqda/text/search.py`)
- Imports stdlib (`array`, `dataclasses`, `typing`, `unicodedata`), `aspicioqda.domain.*`, and `aspicioqda.text.*` only (zero `regex` import; zero `tempfile`).
- `FoldedRevisionView`:
  - Immutable slotted class guarded by `__setattr__` and `__delattr__` (mirroring `PositionMap`), exposing read-only properties `revision_id`, `text_sha256`, `cp_length`, `ignore_case`, `ignore_diacritics`, `canonical_text`, and `folded_text`, while keeping 32-bit unsigned index maps `_cp_start: array('I')` and `_cp_end: array('I')` private.
- `build_search_view(text, revision_id, *, expected_sha256=None, ignore_case=True, ignore_diacritics=True) -> FoldedRevisionView`:
  - Enforces exact types (`str`, `RevisionId` `str`, optional `str` digest, exact `bool` flags), checks `len(text) < 2**32` before populating `array('I')`, rejects lone surrogates with a content-free `ValueError` (`from None`), hashes `text` once via `sha256_text`, and raises `RevisionMismatchError` if `expected_sha256` differs.
  - **Literal `UNICODE_CONTRACT.md` §6 folding pipeline:**
    - When `ignore_case=True`, applies `ch.casefold()` per canonical code point.
    - When `ignore_diacritics=True`, decomposes each folded step via `unicodedata.normalize("NFD", step)` and strips Unicode nonspacing marks (`unicodedata.category(c) == "Mn"`). Under literal NFD + `Mn` stripping, Spanish `ñ` (`U+00F1` -> `n` + `U+0303`) folds to `n` (`ninos` matches `niños`), while remaining distinct when `ignore_diacritics=False`.
    - **Option A (`ignore_diacritics=False`):** applies only `casefold()` (if `ignore_case=True`) or identity, with **zero** NFD normalization (preserving NFC vs NFD distinction per `UNICODE_CONTRACT.md` §6, `ADR-003`, `A7.6`, and `A9.1`). Matches that stop inside an NFD combining sequence are preserved verbatim and flagged honestly as `SplitStatus.SPLIT`.
    - **Trailing `Mn` absorption (`ignore_diacritics=True`):** when a canonical `Mn` code point at index `i` folds to `""` and `_cp_end[-1] == i`, `_cp_end[-1]` extends to `i + 1`, keeping decomposed characters (`cafe\u0301`) and stacked marks (`a\u0323\u0301`) whole without splitting grapheme clusters; leading orphan `Mn` code points are skipped cleanly.
- `fold_query_text(query_text, *, ignore_case, ignore_diacritics) -> str`:
  - Validates via `check_search_query` and exact `bool` flags, folds with the identical per-character pipeline, and raises `ValidationError(ErrorCode.INVALID_TEXT_VALUE, detail={"field": "query", "reason": "folds_empty"})` if the folded query is empty (e.g., combining marks only with `ignore_diacritics=True`).
- `TextSearchHit` and `RevisionSearchPage`: frozen, slotted dataclasses carrying exact `CpRange` anchors, verbatim `matched_text`, bounded `ContextSide` windows (`before`, `after`), and tri-state `SplitStatus` flags (`start_split`, `end_split`).
- `search_revision(view, query, *, skip=0, take=None, cap=LOCATE_CAP) -> RevisionSearchPage`:
  - Enforces strict types and non-negative bounds for `skip`/`take` and `cap >= 1`, refuses option mismatches with `ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "view", "reason": "options_mismatch"})`, and checks `fold_query_text` up front.
  - Scans non-overlapping matches via `folded_text.find(needle, pos)`:
    - Rejects sub-code-point expansion boundaries (`cp_start[f_start] == cp_start[f_start - 1]` or `cp_start[f_end] == cp_start[f_end - 1]`), advancing `pos = f_start + 1` without snapping or rounding (`U+00DF` -> `"ss"`, `U+FB01` -> `"fi"`, `U+FB03` -> `"ffi"`, `U+0130` -> `"i\u0307"`).
    - Enforces optional `whole_word` boundaries using stdlib `unicodedata.category` word characters (`L*`, `N*`, `M*`, `Pc`), advancing `pos = f_start + 1` on rejection.
    - Counts every accepted match in `total_hits`, and materializes `CpRange` + `context_window_verified(...)` **only** for hits inside `[skip, skip + take)` (zero window calls when `take == 0`).

### 2.4 Unit Tests and Independent Reference Oracle
- `tests/unit/test_search_domain.py`: constants, import hygiene, exhaustive `check_search_query` / `check_search_page` / `SearchQuery` validation, `bool`-vs-`int` and subclass rejection, code-point length limits (astral and combining sequences), frozen/slotted checks, and content-free privacy sentinel checks.
- `tests/unit/test_search_text.py`:
  - Spanish J3 accent-insensitive fixtures (`soberania`, NFC & NFD `educacion`, `linguistica`, `ninos` / `niños` literal NFD+`Mn` behavior).
  - NFD `cafe\u0301`, stacked marks `a\u0323\u0301`, leading orphan `\u0301abc`, `ignore_diacritics=False` NFC vs NFD & `SplitStatus.SPLIT` honesty.
  - 1-to-many `casefold()` expansions (`\u00df`, `\ufb01`, `\ufb03`, `\u0130`), overlap recovery after rejected partial match (`s\u00df`), and trailing `Mn` absorption after expansion (`a\u00df\u0301`).
  - Astral emoji (`\U0001f6b2`), ZWJ family, regional flags, NBSP (`\u00a0`), `U+2028`/`U+2029`, and 5 research-baseline fixtures (`Interview_D_unicode`, `F12_Interview_Q_graphemes`, `X06b_EXP006b_V1`, `V5`, `V11`).
  - `whole_word` boundaries (punctuation, NFC/NFD accents, underscores, NBSP, multi-word phrases, start/end of text, punctuation-bounded queries).
  - `LOCATE_CAP` unavailability (`SideStatus.UNAVAILABLE`, `SplitStatus.UNDETERMINED`).
  - `skip`/`take` pagination parity across all slices including `take=0` plus `monkeypatch` spy verifying lazy `context_window_verified` execution.
  - `context_window_verified` parity and no-rehash proof, `FoldedRevisionView` immutability, `RevisionMismatchError`, `options_mismatch`, `folds_empty`, strict type/bound guards, and privacy sentinel checks.
  - Independent token-based brute-force Python reference oracle (no `array('I')`, no `str.find`, no ASCII fast path) verified across all **8 boolean combinations** of `(ignore_case, ignore_diacritics, whole_word)` on a deterministic corpus, 5 baseline fixtures, and 120 Hypothesis-generated adversarial Unicode examples (`@seed(10101)`).

## 3. Verification Commands and Exact Results

### 3.1 Focused Unit & Meta Tests
```powershell
$env:TMPDIR='C:\Users\marco\AppData\Local\Temp'
$env:TEMP='C:\Users\marco\AppData\Local\Temp'
$env:TMP='C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I -m pytest tests/unit/test_search_domain.py tests/unit/test_search_text.py -q --tb=short
```
Result: **121 passed in 0.63s** (exit code 0).

```powershell
.venv\Scripts\python.exe -I -m pytest tests/unit/test_search_domain.py tests/unit/test_search_text.py tests/unit/test_context_window.py -m "not large" -q --tb=short
```
Result: **198 passed, 9 deselected in 3.58s** (exit code 0).

```powershell
.venv\Scripts\python.exe -I -m pytest tests/meta tests/unit/test_search_domain.py tests/unit/test_search_text.py -q --tb=short
```
Result: **177 passed in 8.25s** (exit code 0).

### 3.2 Full Quality Gate (`tools/check.py`)
Command executed from `C:\Users\marco\orca\workspaces\AspicioQDA\a10-1` with Windows `MAX_PATH`-safe temp variables:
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
| `ruff format` | **PASS** | `300 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 219 source files` |
| `import-linter` | **PASS** | `Analyzed 109 files, 610 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `collected 3581 items / 85 deselected / 3496 selected` — `PASS` (0 failures, exit code 0) |
| `pytest large` (`-m large`) | **PASS** | `85 passed, 3496 deselected in 453.01s (0:07:33)` |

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

## 4. File Inventory (`git status --short`)

Modified tracked files (1):
- `src/aspicioqda/text/context.py`

New untracked files (5):
- `src/aspicioqda/domain/search.py`
- `src/aspicioqda/text/search.py`
- `tests/unit/test_search_domain.py`
- `tests/unit/test_search_text.py`
- `docs/evidence/a10-1/A101_EVIDENCE.md`

Total: **6 files** (all uncommitted; zero changes outside the authorized A10.1 file list).

## 5. Known Limitations and Next Increment (`A10.2`)

- **Literal NFD + `Mn` diacritic folding (`UNICODE_CONTRACT.md` §6):** Removing `Mn` marks after NFD folds Spanish `ñ` (`n` + `U+0303`) to `n` when `ignore_diacritics=True`. Users needing strict `ñ` vs `n` distinction disable diacritic folding (`ignore_diacritics=False`).
- **Option A when `ignore_diacritics=False`:** Canonical text is never normalized; NFC and NFD spellings remain distinct, and substring matches ending before a combining mark report `SplitStatus.SPLIT` honestly rather than snapping.
- **Explicitly deferred to `A10.2` and `A10.3`:**
  - `A10.2`: application-layer full-corpus search query/service (`app/search.py`), `RetrievalFilter` scope integration, deterministic cross-document ordering and global pagination (`limit`/`offset`), revision-view caching, and SQLite/storage read integration.
  - `A10.3`: Search & KWIC UI tab in `center_tabs`, worker integration, result navigation to the document viewer, and optional export integration.
- **Native Windows UI run:** Not executed separately because `A10.1` adds zero Qt or UI changes (`tests/ui` ran under headless `offscreen` as part of `tools/check.py`).
