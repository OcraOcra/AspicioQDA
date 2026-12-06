# AspicioQDA Increment A11.2 Evidence Record

Status: **Implemented and verified by implementer (uncommitted, awaiting independent audit and owner acceptance).**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a11-2` |
| Branch | `OcraOcra/a11-2` (branched directly from `OcraOcra/a11-1`) |
| Base commit (`git rev-parse --short HEAD`) | `edf764a` (`feat(domain): add pure comparative retrieval model and canonical validation (A11.1)`) |
| Parent commit | `be30c23` (`docs(a10): record Windows desktop QA sign-off and close A10`) |
| Working tree at start (`git status --porcelain=v1`) | Clean (empty) |
| Committed HEAD at completion | `edf764a` (zero commits created; all A11.2 changes left uncommitted) |
| Runtime | Python 3.15.2 (`.venv`, isolated mode `-I`, offline install from `C:\Users\marco\Projects\AspicioQDA\.wheelhouse`) / SQLite 3.53.4 / `unicodedata` 17.0.0 |
| Schema version | `CURRENT_SCHEMA_VERSION = 3` (strictly preserved; zero schema changes, zero migrations, zero write transactions) |
| Layering / Scope | 100% Qt-free, zero direct `sqlite3` imports in `src/aspicioqda/app/`, zero `regex`/temp/network imports, pure ASCII Python source; zero changes to `ui/`, `storage/`, `interchange/`, `tests/app/golden/a9_1a_baseline.json`, `tools/a91a_golden.py`, ADRs, or topic docs |

## 2. Architecture, Public API, and Invariants

Increment `A11.2` delivers single-read comparative retrieval at the application layer (`src/aspicioqda/app/comparative.py`) with a minimal non-breaking private helper extraction in `src/aspicioqda/app/retrieval.py` (`_matching_codes`, `_build_retrieved_quotations`, `_assemble_code_retrieval`) so `CodeRetrieval` / `MatchedCoding` assembly is shared without altering any public DTO field, function signature, error, or behavior of `retrieve_by_code` / `retrieve_filtered` (`tests/app/test_app_a91a_goldens.py` pinned `PINNED_BODY_SHA256` passes untouched).

### 2.1 Public DTOs and Functions (`src/aspicioqda/app/comparative.py`)

- `ComparativeSlice` (`@dataclass(frozen=True, slots=True)`):
  - `index: int`, `group_id: DocumentGroupId | None`, `canonical_value: str | None`, `is_missing: bool`, `label: str` (stored group name for `GROUPS`; exact canonical value or `""` when `is_missing` is `True` for `ATTRIBUTE`), `documents_in_slice: int`, `documents_with_results: int`, `retrieval: CodeRetrieval`.
- `ComparativeRetrieval` (`@dataclass(frozen=True, slots=True)`):
  - `query: ComparativeQuery`, `code_id: CodeId`, `code_name: str`, `is_codable: bool`, `include_subcodes: bool`, `axis: ComparisonAxis`, `attribute_id: AttributeId | None`, `attribute_name: str | None`, `attribute_type: AttributeType | None`, `slices: tuple[ComparativeSlice, ...]`, `documents_total: int`, `unfiltered_total_quotations: int`, `union_distinct_quotations: int`, `sum_slice_quotations: int`, `overlapping_documents: int`, `overlapping_quotations: int`, `document_names: tuple[DocumentChoice, ...]`.
- `retrieve_comparative(session: ProjectSession, query: ComparativeQuery) -> ComparativeRetrieval`:
  - Checks `type(query) is ComparativeQuery` before opening any transaction, then opens **exactly one** `store.read()` transaction and delegates to `retrieve_comparative_in(read, query)`.
- `retrieve_comparative_in(read: Reader, query: ComparativeQuery) -> ComparativeRetrieval`:
  - Checks `type(query) is ComparativeQuery` and executes all reads inside the caller's open `read` transaction.

### 2.2 Fail-Closed Error Precedence & Privacy (`PRIVACY_SECURITY.md` P3)

1. Pre-read: `type(query) is not ComparativeQuery` -> `ValidationError(ErrorCode.CONSTRAINT_VIOLATION, detail={"field": "comparative_query", "reason": "query_type"})`.
2. Unknown `code_id` -> `ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(query.code_id,), detail={"entity": "code"})`.
3. Comparison axis references:
   - `GROUPS`: unknown `group_id` checked in sorted ID order -> `ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(gid,), detail={"entity": "document_group", "reason": "unknown"})`.
   - `ATTRIBUTE`: delegates to `check_comparative_values` (unknown `attribute_id` -> `REFERENCE_NOT_FOUND`; non-canonical slice value checked in sorted canonical string order -> `ValidationError` carrying `entity_ids=(attribute_id,)` and zero user text).
4. Hierarchy when `query.include_subcodes is True`: validates the entire stored code hierarchy via `repo.list_codes(read)` + `app.hierarchy.validated_children` + `preorder`, failing closed with `IntegrityError(ErrorCode.INVALID_STORED_RECORD, detail={"entity": "code", "reason": "code_hierarchy"})` and zero partial slices. When `query.include_subcodes is False`, the full code hierarchy is not read.

### 2.3 Overlap Transparency & Zero-N+1 Constant-SQL Plan

- **Zero silent deduplication across slices:** Every document belonging to multiple selected groups appears in **every** matching group slice, and every slice's `CodeRetrieval` equals `retrieve_filtered(session, code_id, include_subcodes, single_slice_filter).retrieval` field for field.
- **Exact overlap metrics:** `doc_slice_counts` counts how many selected slices contain each document; `overlapping_documents` counts distinct documents with count `>= 2`; `overlapping_quotations` counts distinct returned quotations whose document has count `>= 2` (handling 3+-way overlaps accurately without double-counting). For `ATTRIBUTE`, slices are pairwise disjoint (`overlapping_documents == 0`, `overlapping_quotations == 0`, `union_distinct_quotations == sum_slice_quotations`).
- **Constant SQL independent of slice count `K`:** Documents, group memberships (or the single attribute's values), candidate codings (`QUERY_CHUNK = 400`), candidate quotations, and all codings of the union of kept quotations are loaded once and partitioned per slice in memory. Spy tests verify identical SQL statement counts for `K = 2`, `K = 10`, and `K = 20` on both axes.

## 3. SQL Oracle Campaigns and Empirical `@pytest.mark.large` Latencies

### 3.1 Independent SQL Oracle (`tests/app/test_app_comparative.py`, 34 tests)

An independent read-only `sqlite3.connect("file:...?mode=ro", uri=True)` oracle (recursive CTE for descendants, `EXISTS` for groups, `EXISTS`/`NOT EXISTS` for attribute values and `Sin valor`, zero imports from production filtering/retrieval) verified:
- Directed edge cases: 2-way and 3-way multi-group overlaps, overlapping documents with zero quotations, empty groups, vanished canonical values, Unicode NFC vs NFD, NBSP vs trailing space vs lowercase, astral emoji, ZWJ sequences, split grapheme clusters, 28-digit canonical decimals, leap dates (`2024-02-29`), boolean `'false'` vs `Sin valor`, non-codable category codes, historical revisions (`seq = 1` preserved after `seq = 2` appended), damaged hierarchy (5 corruption shapes, fail-closed with subcodes / unaffected without), error precedence, privacy sentinels, single-read / zero-write / shared-lock spies, `K = 2 vs 10 vs 20` constant-SQL spies, and `QUERY_CHUNK` boundary invariance (`1, 2, 3, 5`).
- Seeded campaign (`seed=20261205`, **300 comparative queries**, verified against BOTH the SQL oracle AND `retrieve_filtered` per slice):
  ```text
  A11.2 campaign seed=20261205 coverage={'attr_activo': 45, 'attr_cifra': 33, 'attr_fecha': 55, 'attr_sector': 46, 'attribute_axis': 179, 'boolean_false_slice': 35, 'empty_union': 28, 'groups_axis': 121, 'has_empty_slice': 252, 'missing_slice': 114, 'multi_matched_quotation': 48, 'nfc_slice': 26, 'nfd_slice': 24, 'non_empty_union': 272, 'overlapping_groups': 106, 'overlapping_quotations': 81, 'queries': 300, 'subcode_only_slice': 52, 'subcodes_off': 149, 'subcodes_on': 151, 'vanished_slice': 84, 'whitespace_slice': 32}
  ```

### 3.2 Large-Project Verification & Empirical Latencies (`tests/app/test_app_comparative_large.py`, 7 `@pytest.mark.large` tests)

Reused the 300-document, 40-group (60 members each), 21-attribute, 5,404-quotation (`pinned`) and 5,714-quotation (`dispersed`) worlds from `tools/retrieval_filter_benchmark.py`:
- Verified 10-slice and 20-slice simultaneous overlapping groups and all 4 attribute types + `Corpus` with `Sin valor` against BOTH the SQL oracle AND `retrieve_filtered`.
- Seeded large campaigns:
  - `pinned` (`seed=20261206`, 35 queries): `groups_axis=17, attribute_axis=18, candidates_cross_chunk=7, union_cross_chunk=5, overlapping_groups=17, missing_slice=10, non_empty=30`.
  - `dispersed` (`seed=20261207`, 70 queries): `groups_axis=33, attribute_axis=37, candidates_cross_chunk=6, union_cross_chunk=6, overlapping_groups=33, missing_slice=24, non_empty=70`.
- `QUERY_CHUNK` boundary verification: 15 runs across chunk sizes `[399, 400, 401, 2857, 2858, 2859, 2877, 2878, 2879]` — 100% identical results.
- Single-read (`1 read`, `0 writes`) and exact statement-count formula verified at `K = 2, 10, 20` on both worlds.
- Empirical wall-clock latencies (5 runs per scenario; no brittle CI wall-clock assertion):

| World | Scenario | Slices | Union Q | Sum Q | Overlap Docs | Overlap Q | Focused Run Median (min–max) | Full-Gate Run Median (min–max) |
|---|---|---:|---:|---:|---:|---:|---|---|
| `pinned` | `groups_k2_subcodes` | 2 | 192 | 192 | 8 | 0 | `148.50 ms` (`141.29–150.66`) | `167.71 ms` (`162.44–174.03`) |
| `pinned` | `groups_k10_subcodes` | 10 | 2,672 | 5,150 | 190 | 2,478 | `208.11 ms` (`207.07–246.69`) | `239.84 ms` (`233.47–292.90`) |
| `pinned` | `groups_k20_subcodes` | 20 | 2,672 | 12,976 | 280 | 2,672 | `216.11 ms` (`202.39–220.33`) | `245.56 ms` (`235.03–294.24`) |
| `pinned` | `attr_corpus_5slices_with_missing` | 5 | 2,672 | 2,672 | 0 | 0 | `218.14 ms` (`214.86–252.57`) | `239.09 ms` (`235.19–257.59`) |
| `pinned` | `attr_bool_3slices_with_missing` | 3 | 2,672 | 2,672 | 0 | 0 | `209.48 ms` (`208.88–226.33`) | `242.52 ms` (`231.02–293.00`) |
| `dispersed` | `groups_k2_subcodes` | 2 | 268 | 272 | 8 | 4 | `160.12 ms` (`157.35–189.45`) | `175.05 ms` (`174.23–183.99`) |
| `dispersed` | `groups_k10_subcodes` | 10 | 2,858 | 5,542 | 190 | 2,606 | `232.14 ms` (`225.92–242.13`) | `263.88 ms` (`247.33–308.40`) |
| `dispersed` | `groups_k20_subcodes` | 20 | 2,878 | 13,764 | 280 | 2,863 | `238.01 ms` (`223.16–257.97`) | `266.00 ms` (`259.25–317.23`) |
| `dispersed` | `attr_corpus_5slices_with_missing` | 5 | 2,878 | 2,878 | 0 | 0 | `241.82 ms` (`233.54–271.17`) | `262.86 ms` (`256.32–264.19`) |
| `dispersed` | `attr_bool_3slices_with_missing` | 3 | 2,878 | 2,878 | 0 | 0 | `230.50 ms` (`226.70–241.40`) | `255.82 ms` (`253.85–319.35`) |

Going from `K = 10` to `K = 20` overlapping groups (more than doubling `sum_slice_quotations` from 5,542 to 13,764 on the dispersed world) adds only ~2–8 ms of pure in-memory partitioning.

## 4. Verification Commands and Exact Results

### 4.1 Focused Comparative, Golden, Meta, and Layering Checks

```powershell
$env:TMPDIR = 'C:\Users\marco\AppData\Local\Temp'
$env:TEMP = 'C:\Users\marco\AppData\Local\Temp'
$env:TMP = 'C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I -m pytest tests/app/test_app_comparative.py tests/app/test_app_comparative_large.py -v --tb=short
```
Result: **41 passed in 169.21s (0:02:49)** (exit code 0).

```powershell
.venv\Scripts\python.exe -I -m pytest tests/app/test_app_a91a_goldens.py tests/meta/ -q --tb=short
```
Result: **113 passed in 8.53s** (exit code 0; `a9_1a_baseline.json` and `PINNED_BODY_SHA256` untouched).

### 4.2 Full Quality Gate (`tools/check.py`)

Command executed from `C:\Users\marco\orca\workspaces\AspicioQDA\a11-2` (outside the restricted Windows sandbox so all 16 NTFS junction/hardlink storage tests execute cleanly):
```powershell
$env:TMPDIR = 'C:\Users\marco\AppData\Local\Temp'
$env:TEMP = 'C:\Users\marco\AppData\Local\Temp'
$env:TMP = 'C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I tools\check.py
```

Exit code: **0** (**8/8 PASS**, total wall time `18m17s`):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `315 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 230 source files` |
| `import-linter` | **PASS** | `Analyzed 113 files, 653 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3719 passed, 5 skipped, 95 deselected in 548.51s (0:09:08)` |
| `pytest large` (`-m large`) | **PASS** | `95 passed, 3724 deselected in 535.91s (0:08:55)` |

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

## 5. File Inventory (`git status --short`)

```text
 M src/aspicioqda/app/retrieval.py
?? docs/evidence/a11-2/A112_EVIDENCE.md
?? src/aspicioqda/app/comparative.py
?? tests/app/test_app_comparative.py
?? tests/app/test_app_comparative_large.py
```

- Modified tracked files: **1** (`src/aspicioqda/app/retrieval.py`: minimal private helper extraction `_matching_codes`, `_build_retrieved_quotations`, `_assemble_code_retrieval`; zero public API/DTO/behavior changes).
- New untracked files: **4** (`src/aspicioqda/app/comparative.py`, `tests/app/test_app_comparative.py`, `tests/app/test_app_comparative_large.py`, `docs/evidence/a11-2/A112_EVIDENCE.md`).
- Committed `HEAD`: `edf764a` (zero commits created; uncommitted working tree ready for independent read-only audit).

## 6. Known Limitations and Next Increment (`A11.3`)

- **Candidate-quotation loading cost:** Identical to `app/retrieval.py` (`A9.1d` accepted limitation), `retrieve_comparative_in` loads candidate quotations for the selected code(s) before keeping the union across slices; loading codings and building `QuotationView`/`MatchedCoding` runs once only over the kept union. Empirical latency across 20 overlapping groups (13,764 slice-sum quotations) on the 300-document dispersed world is ~238–266 ms median.
- **UI surface (`A11.3`):** Central `Comparación` tab, `ComparisonDialog`, `Lado a lado` / `Uno tras otro` responsive layout, ID-based jump, verified `ContextDialog`, and native Windows UI QA are deferred to `A11.3`.
- **Native Windows UI run:** Not executed separately because `A11.2` adds zero Qt or UI code (`tests/ui` ran under offscreen mode inside `tools/check.py`).
