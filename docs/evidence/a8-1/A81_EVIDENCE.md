# AspicioQDA Increment A8.1 Evidence Record

Status: **Implemented and verified by implementer (uncommitted, awaiting independent audit and owner acceptance).**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\m4-a8-1` |
| Branch | `OcraOcra/m4-a8-1` (branched from `m1/a9`) |
| Base commit (`git rev-parse --short HEAD`) | `dac9b53` (`docs(handoff): record A9 closeout and next milestone`) |
| Working tree at start (`git status --porcelain=v1`) | Clean (empty) |
| Committed HEAD at completion | `dac9b53` (zero commits created; all A8.1 changes left uncommitted) |
| Python / SQLite runtime | Python 3.15.2 (`.venv`, isolated mode `-I`, offline install from local wheelhouse) / SQLite 3.53.4 |
| Parent checkout (`C:\Users\marco\Projects\AspicioQDA`) | Untouched |

## 2. Summary of Changes and Design Choices

### 2.1 Pure Domain (`src/aspicioqda/domain/` — zero I/O, zero SQLite, zero Qt)
- `src/aspicioqda/domain/ids.py`: added `MemoId = NewType("MemoId", str)`.
- `src/aspicioqda/domain/records.py`:
  - Added `MemoTargetKind = Literal["document", "quotation", "code"]`.
  - Added frozen, slotted `Memo` (`id`, `title`, `body`, `created_at`, `created_by`, `modified_at`, `modified_by`) validating schema-level invariants: canonical lowercase UUIDs, UTC millisecond `Z` timestamps, non-empty title (`>= 1` code point), empty body allowed, no `U+0000`, no lone surrogates, verbatim text with zero trimming or Unicode normalization.
  - Added frozen, slotted `MemoLink` (`memo_id`, `document_id`, `quotation_id`, `code_id`, `created_at`, `created_by`) enforcing that exactly one of `(document_id, quotation_id, code_id)` is non-`None`, plus type-safe `target_kind` and `target_id` properties.
- `src/aspicioqda/domain/memos.py`:
  - Application-command policy mirroring `src/aspicioqda/domain/groups.py`:
    - `MAX_MEMO_TITLE_CODE_POINTS: Final = 128`
    - `check_memo_title(title)`: requires `type(title) is str`, 1 to 128 Unicode code points, not whitespace-only (`all(char.isspace() for char in title)` refused), no `U+0000`, no lone surrogates; preserves surrounding whitespace and NFC/NFD verbatim.
    - `check_memo_body(body)`: requires `type(body) is str`, empty `""` allowed, no `U+0000`, no lone surrogates; preserves verbatim text.
    - All `ValidationError` details carry only `field` and `reason` tokens (never user text).

### 2.2 Additive Schema v3 (`src/aspicioqda/storage/schema.py`)
- Kept `SCHEMA_V1` (`SHA-256: 0e646b30867422bedcd8fb08a43d57bd61ad5617c4b73b1c7e5b3c9c85dfe508`) and `SCHEMA_V2_STEP` (`SHA-256: 745fb726ed40da8f1f3396a3b5a32f2c82ea792cb7b40fe9ff74575e394240d6`) byte-for-byte unchanged.
- Bumped `CURRENT_SCHEMA_VERSION = 3` and added `SCHEMA_V3_STEP` (pinned `SHA-256: 8933e94eef92127a28f9115baaed1ba57d6502db6b10b122bdb7d70800e9092e`):
  - `memo` (`STRICT`): `id` (canonical UUID PK), `title` (non-empty, NO `UNIQUE` index per `DATA_MODEL.md` §2.3 and ADR-006), `body` (`DEFAULT ''`), and 4 audit columns (`created_at`, `created_by`, `modified_at`, `modified_by`, all author refs `ON DELETE RESTRICT`). Every TEXT column carries `instr(col, char(0)) = 0`.
  - `memo_link` (`STRICT`):
    - **`memo_id`**: `REFERENCES memo(id) ON DELETE CASCADE` (deleting a memo removes only its links, preserving all linked entities).
    - **`document_id`**, **`quotation_id`**, **`code_id`**: nullable, each **`ON DELETE RESTRICT`** (owner-mandated policy matching the v2 precedent and `DATA_MODEL.md` §4 so no bare `DELETE` can drop links or targets silently).
    - `created_at`, `created_by` (`REFERENCES author(id) ON DELETE RESTRICT`).
    - Table constraint: `CHECK ((document_id IS NOT NULL) + (quotation_id IS NOT NULL) + (code_id IS NOT NULL) = 1)`.
  - Six indexes on `memo_link`:
    - Partial unique indexes: `memo_link_doc`, `memo_link_quo`, `memo_link_code` (`WHERE <target> IS NOT NULL`).
    - Non-partial reverse-lookup / FK indexes: `memo_link_by_document (document_id)`, `memo_link_by_quotation (quotation_id)`, `memo_link_by_code (code_id)` (non-partial so SQLite's FK enforcement can use them on parent `DELETE`/`UPDATE`, matching `code_by_parent` in `SCHEMA_V1`).
  - Zero triggers, zero new views, compatible with `trusted_schema = OFF`.

### 2.3 Forward Migrations `2 -> 3` and `1 -> 2 -> 3`
- `src/aspicioqda/storage/migrations.py`: registered `Migration(2, 3, "memos", schema.SCHEMA_V3_STEP)` in `PRODUCTION_MIGRATIONS` and `(3, integrity.check_full_v3)` in `source_checks` while retaining `(1, integrity.check_full_v1)` and `(2, integrity.check_full_v2)`.
- `src/aspicioqda/app/session.py`:
  - `ProjectSession._verify_migrated` dynamically selects `PRODUCTION_MIGRATIONS.source_check(result.to_version)` (now `check_full_v3` when migrating to v3).
  - Updated `migration_refusal_for` to propagate `reached_version` from multi-step migration errors (e.g., if step `1 -> 2` commits and step `2 -> 3` fails or has uncertain commit outcome).
- `src/aspicioqda/ui/messages.py`: updated `migration_consent_text` wording so it accurately covers existing data for both `1 -> 3` and `2 -> 3` migrations (using `\uXXXX` escapes).
- `tools/fault_harness.py` & `tools/fault_worker.py`: updated `migration_state`, `_V1_STATE`/`_V2_STATE`/`_V3_STATE`, `scenario_migrate_production`, and `migrate_production` to support schema v3 (multi-step `1 -> 2 -> 3` and `2 -> 3`).

### 2.4 Versioned Integrity Checks (`src/aspicioqda/storage/integrity.py`)
- Added `V3: Final = 3`, `EntityKind.MEMO = "memo"`, `EntityKind.MEMO_LINK = "memo_link"`, `_TEXT_COLUMNS_V3`, and `check_full_v3(store)`.
- Kept `check_full_v1` and `check_full_v2` (and all v1 golden reports and `_TEXT_COLUMNS_V1`/`_TEXT_COLUMNS_V2`) strictly unchanged.
- `_foreign_keys` handles `EntityKind.MEMO_LINK` safely even on externally tampered rows with 0 or >1 non-null targets: resolves `entity_id = memo_id` and selects the specific broken target column named by `pragma_foreign_key_check`'s `parent` column (falling back to the first non-null target for `memo`/`author` FK breaks, or `None` if 0 targets), always sanitized through `_safe_id`.
- `_classify_sqlite_check` maps `CHECK` and index errors on `memo` and `memo_link` to `EntityKind.MEMO` / `EntityKind.MEMO_LINK` with zero content leakage.

## 3. Verification Commands and Raw Results

### 3.1 Environment Note on `TMPDIR`
During the initial full-gate run, Orca's shell set `TMPDIR` to a 74-character path (`C:\Users\marco\AppData\Roaming\orca\acp-temp\antigravity\run-KjGfQj`), which pushed 4 pre-existing long-path privacy tests (`tests/app/test_app_session.py::test_refusals_and_warnings_hold_no_names_or_paths` and 3 tests in `tests/storage/test_recovery.py`) past Windows `MAX_PATH` (259 UTF-16 code units). Setting `TMPDIR`, `TEMP`, and `TMP` to the standard Windows local temp folder (`C:\Users\marco\AppData\Local\Temp`) resolved the environmental path-length overflow with zero changes to those tests.

### 3.2 Focused A8.1 Verification
```powershell
.venv\Scripts\python.exe -I -m pytest tests/unit/test_memos.py tests/storage/test_schema_v3.py tests/app/test_app_migration.py -q --tb=short
```
Result: **118 passed in 6.45s** (exit code 0).

### 3.3 Full Quality Gate (`tools/check.py`)
Command executed from `C:\Users\marco\orca\workspaces\AspicioQDA\m4-a8-1`:
```powershell
$env:TMPDIR = "C:\Users\marco\AppData\Local\Temp"
$env:TEMP = "C:\Users\marco\AppData\Local\Temp"
$env:TMP = "C:\Users\marco\AppData\Local\Temp"
.venv\Scripts\python.exe -I tools\check.py
```

Exit code: **0** (**8/8 PASS**):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `286 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 208 source files` |
| `import-linter` | **PASS** | `Analyzed 102 files, 556 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3325 passed, 5 skipped, 85 deselected in 584.45s (0:09:44)` |
| `pytest large` (`-m large`) | **PASS** | `85 passed, 3330 deselected in 498.37s (0:08:18)` |

The 5 skipped tests in `pytest` are the same pre-existing environmental/platform skips as the A9 closure baseline (`test_location.py:285`, `test_locking.py:392` symlink privilege; `test_ui_a93c32_modal_focus.py:329,348` and `test_ui_a93c3_geometry.py:289` native Windows platform guards).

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

Modified tracked files (18):
- `src/aspicioqda/app/session.py`
- `src/aspicioqda/domain/ids.py`
- `src/aspicioqda/domain/records.py`
- `src/aspicioqda/storage/integrity.py`
- `src/aspicioqda/storage/migrations.py`
- `src/aspicioqda/storage/schema.py`
- `src/aspicioqda/ui/messages.py`
- `tests/app/test_a7_integration.py`
- `tests/app/test_app_migration.py`
- `tests/storage/conftest.py`
- `tests/storage/migration_support.py`
- `tests/storage/test_integrity.py`
- `tests/storage/test_migrations.py`
- `tests/storage/test_schema_v2.py`
- `tests/ui/test_ui_a7_integration.py`
- `tests/ui/test_ui_migration.py`
- `tools/fault_harness.py`
- `tools/fault_worker.py`

New untracked files (4):
- `docs/evidence/a8-1/A81_EVIDENCE.md`
- `src/aspicioqda/domain/memos.py`
- `tests/storage/test_schema_v3.py`
- `tests/unit/test_memos.py`

## 5. Known Limitations and Carried-Forward Items

- **Deferred documentation sync:** `docs/architecture/DATA_MODEL.md`, ADRs, `docs/product/MVP_SCOPE.md`, `docs/roadmap/ROADMAP.md`, and `docs/development/PROJECT_HANDOFF.md` were deliberately not modified in A8.1 per owner instruction (`DATA_MODEL.md` schema v3 / `memo_link` FK policy reconciliation is deferred to a separate doc-sync commit).
- **Explicitly out of scope for A8.1:**
  - `storage/repo.py` memo CRUD and batch queries (deferred to A8.2);
  - `app/memos.py` commands/queries and `edit_quotation_comment` (deferred to A8.2);
  - Memos UI, `Ctrl+M`, central tab 2, and quotation comment dialogs (deferred to A8.3).
- **Process-kill fault campaign:** `tools/fault_harness.py` and `tools/fault_worker.py` were updated and static-checked (`ruff`, `mypy`, `tests/storage/test_fault_harness.py`) for schema v3, but no destructive `--destructive` process-kill campaign was executed in A8.1.
- **Native Windows UI run:** Headless `offscreen` Qt tests ran as part of `tools/check.py`; no separate native `ASPICIOQDA_UI_TEST_PLATFORM=windows` run was executed (A8.1 adds no new UI widgets or dialogs).

## 6. Independent Audit Remediation Round (2026-12-02)

Following `Aspicio-Auditor`'s independent audit of uncommitted A8.1, two targeted remediations were applied on the same uncommitted tree (`HEAD` unchanged at `dac9b53`; parent checkout `C:\Users\marco\Projects\AspicioQDA` untouched; `docs/architecture/DATA_MODEL.md` untouched):

### 6.1 Summary of Remediations
1. **Fix 1 (Medium — Truthful UI messages on partial multi-step migration `1 -> 2 -> 3`):**
   - `src/aspicioqda/ui/worker.py`: added `reached_version: int | None = None` to `ErrorInfo` and populated it from `SessionRefusal.reached_version` in `SessionWorker._execute`.
   - `src/aspicioqda/app/session.py`: ensured `migration_refusal_for` preserves `reached_version` on every refusal path whenever `exc.detail["reached_version"]` is an `int`, including `_ORDINARY_MIGRATION_REFUSALS`.
   - `src/aspicioqda/ui/messages.py`: added optional keyword-only `reached_version: int | None = None` to `refusal_text(...)`. When `reached_version is None`, existing messages are preserved verbatim. When `refusal_kind == "migration_failed"` and `reached_version is not None`, the message reports truthfully that format `{reached_version}` was reached and the project was not opened (never claiming `"no se modific\u00f3"`), noting that the verified backup remains in the backups folder for manual restoration and reopening can complete the remaining migration. When `refusal_kind == "migration_uncertain"` and `reached_version is not None`, the message states that migration completed up to format `{reached_version}` and the following step's commit outcome is uncertain (`formato {reached_version}` or next format), nothing was opened, and nothing was retried.
   - `src/aspicioqda/ui/main_window.py`: passed `reached_version=error.reached_version` from `MainWindow._error_text` to `messages.refusal_text`.
   - `tests/ui/test_ui_migration.py` & `tests/app/test_app_migration.py`: added tests covering step-1 failure before commit (`reached_version is None`, `"no se modific\u00f3"` preserved), step-2 failure after `1 -> 2` commit (`ErrorInfo.reached_version == 2`, banner names `formato 2` and omits `"no se modific\u00f3"`), step-2 `COMMIT_OUTCOME_UNKNOWN` after `1 -> 2` commit (`ErrorInfo.reached_version == 2`, banner names `formato 2` and `formato siguiente`), `_ORDINARY_MIGRATION_REFUSALS` `reached_version` preservation, and content-free privacy checks.
2. **Fix 2 (Minor — Non-partial `memo_link_by_memo` index in `SCHEMA_V3_STEP`):**
   - `src/aspicioqda/storage/schema.py`: added `CREATE INDEX memo_link_by_memo ON memo_link (memo_id)` to `SCHEMA_V3_STEP` (now 2 tables and 7 indexes; `SCHEMA_V1`, `SCHEMA_V2_STEP`, and `memo_link` FK delete actions `ON DELETE CASCADE` on `memo_id` / `ON DELETE RESTRICT` on `document_id`, `quotation_id`, `code_id` unchanged).
   - **New pinned `SCHEMA_V3_STEP` SHA-256:** `c487220b5a070b8c7836b444071090237a02fcb2f589db37ec13fdd27e6d8e2f` (supersedes the pre-remediation 6-index digest `8933e94eef92127a28f9115baaed1ba57d6502db6b10b122bdb7d70800e9092e` in §2.2).
   - `tests/storage/test_schema_v3.py`: updated pinned SHA-256 and 7-index check, verified fresh v3 vs migrated `1 -> 3` and `2 -> 3` schema parity, and added `test_memo_link_by_memo_index_is_used_for_memo_lookups` confirming `EXPLAIN QUERY PLAN SELECT * FROM memo_link WHERE memo_id = ?` uses `memo_link_by_memo` (`SEARCH memo_link USING INDEX memo_link_by_memo (memo_id=?)`).

### 6.2 Post-Remediation Verification Results

Focused remediation suite:
```powershell
$env:TMPDIR = "C:\Users\marco\AppData\Local\Temp"
$env:TEMP = "C:\Users\marco\AppData\Local\Temp"
$env:TMP = "C:\Users\marco\AppData\Local\Temp"
.venv\Scripts\python.exe -I -m pytest tests/unit/test_memos.py tests/storage/test_schema_v3.py tests/app/test_app_migration.py tests/ui/test_ui_migration.py -q --tb=short
```
Result: **138 passed in 14.99s** (exit code 0).

Full quality gate (`.venv\Scripts\python.exe -I tools\check.py` with `TMPDIR`/`TEMP`/`TMP` set to `C:\Users\marco\AppData\Local\Temp`):
Exit code: **0** (**8/8 PASS**):

| Step | Result | Observed Output |
|---|---|---|
| `source scan` | **PASS** | `no forbidden patterns` |
| `research baseline` | **PASS** | `manifest complete; every hash matches` |
| `ruff format` | **PASS** | `287 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 208 source files` |
| `import-linter` | **PASS** | `Analyzed 102 files, 556 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3329 passed, 5 skipped, 85 deselected in 626.20s (0:10:26)` |
| `pytest large` (`-m large`) | **PASS** | `85 passed, 3334 deselected in 466.28s (0:07:46)` |

### 6.3 Updated File Inventory (`git status --short`)

Modified tracked files (20):
- `src/aspicioqda/app/session.py`
- `src/aspicioqda/domain/ids.py`
- `src/aspicioqda/domain/records.py`
- `src/aspicioqda/storage/integrity.py`
- `src/aspicioqda/storage/migrations.py`
- `src/aspicioqda/storage/schema.py`
- `src/aspicioqda/ui/main_window.py`
- `src/aspicioqda/ui/messages.py`
- `src/aspicioqda/ui/worker.py`
- `tests/app/test_a7_integration.py`
- `tests/app/test_app_migration.py`
- `tests/storage/conftest.py`
- `tests/storage/migration_support.py`
- `tests/storage/test_integrity.py`
- `tests/storage/test_migrations.py`
- `tests/storage/test_schema_v2.py`
- `tests/ui/test_ui_a7_integration.py`
- `tests/ui/test_ui_migration.py`
- `tools/fault_harness.py`
- `tools/fault_worker.py`

New untracked files (4):
- `docs/evidence/a8-1/A81_EVIDENCE.md`
- `src/aspicioqda/domain/memos.py`
- `tests/storage/test_schema_v3.py`
- `tests/unit/test_memos.py`

