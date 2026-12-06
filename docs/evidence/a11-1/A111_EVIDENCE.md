# AspicioQDA Increment A11.1 Evidence Record

Status: **Implemented and verified by implementer (uncommitted, awaiting independent audit and owner acceptance).**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\a11-1` |
| Branch | `OcraOcra/a11-1` (branched directly from `OcraOcra/a10-3`) |
| Base commit (`git rev-parse --short HEAD`) | `be30c23` (`docs(a10): record Windows desktop QA sign-off and close A10`) |
| Parent commit | `6c53fec` (`feat(ui): add central Search & KWIC tab, jump-to-offset, and Windows QA (A10.3)`) |
| Working tree at start (`git status --porcelain=v1`) | Clean (empty) |
| Committed HEAD at completion | `be30c23` (zero commits created; all A11.1 changes left uncommitted) |
| Runtime | Python 3.15.2 (`.venv`, isolated mode `-I`, offline install from `C:\Users\marco\Projects\AspicioQDA\.wheelhouse`) / SQLite 3.53.4 / `unicodedata` 17.0.0 |
| Layering / Scope | Strictly additive, 100% Qt-free, 100% SQLite-free, zero `regex` imports, zero filesystem/temp/network imports; zero modifications to any existing file (`storage/`, `app/`, `interchange/`, `ui/`, `tools/`, `domain/`, `pyproject.toml`, `a9_1a_baseline.json`, ADRs, or topic docs) |

## 2. Scope, Approved Decisions, and API Summary

Increment `A11.1` implements the pure domain comparative retrieval model, canonical value validation, and unit tests for Milestone `A11` (Basic comparative retrieval), strictly following `CLAUDE.md`, `ADR-003`, `DATA_MODEL.md` §2.3–§2.4, `UNICODE_CONTRACT.md`, `PRIVACY_SECURITY.md` P3, `MVP_SCOPE.md` §2 A11, and the owner-approved A11 blueprint (`a11-comparative-decisions.md`):

- **Locked decision D2:** `MIN_COMPARISON_SLICES = 2`, `MAX_COMPARISON_SLICES = 20`.
- **Locked decision D3:** Pure slice comparison — `ComparativeQuery` carries only `(code_id, include_subcodes, axis)` with no nested `base_filter` field.
- **Locked decision D4:** Group comparisons exclude any synthetic `"Sin grupo"` slice (`DocumentGroupId`-only slices), while attribute comparisons explicitly support `"Sin valor"` (`AttributeSliceSpec(None)`).

### 2.1 Pure Domain Module (`src/aspicioqda/domain/comparative.py`)

Imports only stdlib (`collections.abc`, `dataclasses`, `enum`, `typing`) and sibling `aspicioqda.domain.*` modules (`attribute_values`, `errors`, `ids`). Pure ASCII source.

- `ComparisonAxis(StrEnum)`: `GROUPS = "groups"`, `ATTRIBUTE = "attribute"`.
- Constants: `MIN_COMPARISON_SLICES: Final = 2`, `MAX_COMPARISON_SLICES: Final = 20`.
- `AttributeSliceSpec` (`@dataclass(frozen=True, slots=True)`):
  - `value: str | None` (`None` represents explicit `Sin valor`, i.e., absence of a row in `document_attribute_value`).
  - Non-`None` requires exact `type(value) is str` (`CONSTRAINT_VIOLATION`, `field="comparison_value"`, `reason="value_type"`), non-empty (`INVALID_TEXT_VALUE`, `reason="empty"`), no `U+0000` (`INVALID_TEXT_VALUE`, `reason="nul_character"`), and no lone surrogates `0xD800..0xDFFF` (`INVALID_TEXT_VALUE`, `reason="lone_surrogate"`).
  - Preserves whitespace, case, and NFC/NFD spellings verbatim.
  - Property `is_missing -> bool` (`self.value is None`).
- `GroupComparison` (`@dataclass(frozen=True, slots=True)`):
  - `group_ids: tuple[DocumentGroupId, ...]`.
  - Validates exact `tuple`, `MIN_COMPARISON_SLICES <= len <= MAX_COMPARISON_SLICES` (`too_few_slices` with `CONSTRAINT_VIOLATION`, `too_many_slices` with `VALUE_TOO_LARGE`), exact canonical lowercase UUID strings (`group_id_format`), and strictly distinct group IDs (`duplicate_slice`, carrying canonical `entity_ids=(group_id,)`). Preserves exact caller order.
  - Property `axis -> ComparisonAxis` (`ComparisonAxis.GROUPS`).
  - Method `restricted_to(known_groups: Collection[DocumentGroupId]) -> GroupComparison | None`: preserves original order for retained IDs and returns `None` when fewer than `MIN_COMPARISON_SLICES` remain (never returns a 1-slice comparison).
- `AttributeComparison` (`@dataclass(frozen=True, slots=True)`):
  - `attribute_id: AttributeId`, `slices: tuple[AttributeSliceSpec, ...]`.
  - Validates canonical lowercase UUID for `attribute_id` (`attribute_id_format`), exact `tuple` (`slices_not_a_tuple`), `MIN_COMPARISON_SLICES <= len <= MAX_COMPARISON_SLICES`, exact `AttributeSliceSpec` elements (`slice_type`), and strictly distinct slice values (`duplicate_slice`: at most one `None` and no duplicate exact strings — keeping NFC vs NFD, NBSP vs ASCII space, whitespace, and `"false"` vs `None` distinct). Preserves exact caller order.
  - Property `axis -> ComparisonAxis` (`ComparisonAxis.ATTRIBUTE`).
- `ComparativeQuery` (`@dataclass(frozen=True, slots=True)`):
  - `code_id: CodeId`, `include_subcodes: bool`, `axis: GroupComparison | AttributeComparison`.
  - Validates canonical lowercase UUID for `code_id` (`code_id_format`), exact `bool` for `include_subcodes` (`include_subcodes_not_bool`), and exact `GroupComparison` or `AttributeComparison` for `axis` (`axis_type`).
  - Properties / helpers: `comparison_axis`, `slice_count`, `restricted_to_groups(known_groups)` (narrows `GroupComparison` or returns `None` if `< 2` remain; returns `self` unchanged for `AttributeComparison`), and `references_attribute(attribute_id)`.
- `check_comparative_values(query: ComparativeQuery, types: Mapping[AttributeId, AttributeType]) -> None`:
  - Validates exact `type(query) is ComparativeQuery` (`query_type`).
  - Returns `None` for `GroupComparison`.
  - For `AttributeComparison`: refuses unknown `attribute_id` with `ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(attribute_id,), detail={"entity": "attribute", "reason": "unknown"})`, then validates every non-`None` `slice.value` in **sorted canonical string order** via `domain.attribute_values.check_canonical(attr_type, value, field="comparison_value")`, attaching `entity_ids=(attribute_id,)` and never including user value text.

### 2.2 Unit Tests (`tests/unit/test_domain_comparative.py`)

148 unit test cases covering:
- Constants, `ComparisonAxis` enum values, exact 3-field `ComparativeQuery` shape (D3), and forbidden-import hygiene check.
- `AttributeSliceSpec`: `Sin valor` (`None`), verbatim Unicode/whitespace preservation, strict non-`str` / `str`-subclass rejection, empty string, `U+0000`, and lone surrogates.
- `GroupComparison` and `AttributeComparison`: slice bounds (`0`, `1`, `2`, `20`, `21`), caller-order preservation, immutability/slotted/hashability, duplicate group IDs / duplicate strings / duplicate `None`, non-canonical / uppercase / malformed / non-`str` UUIDs, strict container & element types, and exact Unicode distinctness (NFC vs NFD, NBSP vs space, leading/trailing whitespace, ZWJ, astral emoji, `"false"` vs `None`).
- `GroupComparison.restricted_to`, `ComparativeQuery.restricted_to_groups`, and `ComparativeQuery.references_attribute`.
- `check_comparative_values`: all 4 `AttributeType` (`TEXT`, `NUMBER`, `DATE`, `BOOLEAN`), `Sin valor` alongside `'false'`, non-canonical numbers (`"1.50"`, `"-0"`, `"3,5"`, `"+1"`, `"1e3"`, `"007"`, `".5"`, `"5."`, Arabic-Indic digit, 29 digits), invalid/leap dates (`"2025-02-29"` vs `"2024-02-29"`, `"1900-02-29"`, `"0000-01-01"`), invalid booleans, unknown attribute `REFERENCE_NOT_FOUND`, and deterministic sorted canonical string error order.
- Content-free privacy sentinel checks (`PRIVACY_SECURITY.md` P3) confirming user text/values never appear in `str(err)`, `repr(err)`, `err.detail`, or `err.entity_ids`.

## 3. Verification Commands and Exact Results

### 3.1 Focused Unit & Meta Tests

```powershell
$env:TMPDIR = 'C:\Users\marco\AppData\Local\Temp'
$env:TEMP = 'C:\Users\marco\AppData\Local\Temp'
$env:TMP = 'C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I -m pytest tests/unit/test_domain_comparative.py -q --tb=short
```
Result: **148 passed in 0.65s** (exit code 0).

```powershell
$env:TMPDIR = 'C:\Users\marco\AppData\Local\Temp'
$env:TEMP = 'C:\Users\marco\AppData\Local\Temp'
$env:TMP = 'C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I -m pytest tests/unit/test_domain_comparative.py tests/meta/ -v
```
Result: **204 passed in 10.62s** (exit code 0).

### 3.2 Full Quality Gate (`tools/check.py`)

Command executed from `C:\Users\marco\orca\workspaces\AspicioQDA\a11-1`:
```powershell
$env:TMPDIR = 'C:\Users\marco\AppData\Local\Temp'
$env:TEMP = 'C:\Users\marco\AppData\Local\Temp'
$env:TMP = 'C:\Users\marco\AppData\Local\Temp'
.venv\Scripts\python.exe -I tools\check.py
```

Exit code: **0** (**8/8 PASS**):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `311 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 227 source files` |
| `import-linter` | **PASS** | `Analyzed 112 files, 645 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3685 passed, 5 skipped, 88 deselected in 526.95s (0:08:46)` |
| `pytest large` (`-m large`) | **PASS** | `88 passed, 3690 deselected in 474.62s (0:07:54)` |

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

*(Note: An initial sandboxed run of `tools/check.py` failed 16 Windows storage tests with `PermissionError: [WinError 5] Access is denied` on `_winapi.CreateJunction` / `os.link` due to sandbox restrictions, plus 1 intermittent handle-count jitter `218 <= 216` in `test_repeated_acquire_and_release_leak_no_handles`. Running `tools/check.py` outside the sandbox passed 8/8 with 0 failures.)*

## 4. File Inventory (`git status --short`)

```text
?? docs/evidence/a11-1/A111_EVIDENCE.md
?? src/aspicioqda/domain/comparative.py
?? tests/unit/test_domain_comparative.py
```

- Modified tracked files: **0**
- New untracked files: **3** (`src/aspicioqda/domain/comparative.py`, `tests/unit/test_domain_comparative.py`, `docs/evidence/a11-1/A111_EVIDENCE.md`)
- Committed `HEAD`: `be30c23` (clean, uncommitted working tree ready for independent read-only audit).

## 5. Known Limitations and Next Increment (`A11.2`)

- **Scope of `A11.1`:** Pure domain value objects and canonical value validation only. Existence checks against project storage (`code_id`, `group_ids`, `attribute_id`), single-read SQLite retrieval, overlap metrics, independent SQL oracle verification, and `@pytest.mark.large` verification are deferred to `A11.2`.
- **UI surface (`A11.3`):** Central `Comparación` tab, `ComparisonDialog`, `Lado a lado` / `Uno tras otro` layout toggle, ID-based jump, verified `ContextDialog`, and native Windows UI QA are deferred to `A11.3`.
- **Native Windows UI run:** Not executed separately because `A11.1` adds zero Qt or UI code (`tests/ui` ran under offscreen mode inside `tools/check.py`).
