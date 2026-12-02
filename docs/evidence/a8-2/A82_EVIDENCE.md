# AspicioQDA Increment A8.2 Evidence Record

Status: **Implemented and verified by implementer (uncommitted, awaiting independent audit and owner acceptance).**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Child worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\m4-a8-2` |
| Branch | `OcraOcra/m4-a8-2` (branched from `OcraOcra/m4-a8-1`) |
| Base commit (`git rev-parse --short HEAD`) | `bcdab07` (`feat(storage): add schema v3 memos, 2->3 migration, and domain validation (A8.1)`) |
| Parent commit | `dac9b53` (`docs(handoff): record A9 closeout and next milestone`) |
| Working tree at start (`git status --porcelain=v1`) | Clean (empty) |
| Committed HEAD at completion | `bcdab07` (zero commits created; all A8.2 changes left uncommitted) |
| Python / SQLite runtime | Python 3.15.2 (`.venv`, isolated mode `-I`, offline install from `C:\Users\marco\Projects\AspicioQDA\.wheelhouse`) / SQLite 3.53.4 |
| `C:\Users\marco\Projects\AspicioQDA` & `C:\Users\marco\orca\workspaces\AspicioQDA\m4-a8-1` | Untouched |
| `src/aspicioqda/ui/`, `storage/schema.py`, `docs/architecture/DATA_MODEL.md`, ADRs, `MVP_SCOPE.md`, `ROADMAP.md`, `PROJECT_HANDOFF.md` | Untouched |

## 2. Summary of Changes and Design Choices

### 2.1 Domain Quotation Comment Validation (`src/aspicioqda/domain/memos.py`)
- Added `check_quotation_comment(comment: str) -> None` requiring `type(comment) is str`, allowing `""`, refusing `U+0000` and lone surrogates, and preserving text verbatim (zero trimming, zero Unicode normalization) with content-free `ValidationError(ErrorCode.INVALID_TEXT_VALUE, detail={"field": "comment", "reason": ...})`.

### 2.2 Storage Repository (`src/aspicioqda/storage/repo.py`)
- Extended `_EXISTS` with `"memo"` and `_checked` with `Memo` and `MemoLink`.
- **Memo CRUD:**
  - `insert_memo(tx, memo)` (titles non-unique per ADR-006; duplicate id refused with `DUPLICATE_ENTITY`).
  - `get_memo(q, memo_id)` and `list_memos(q)` (`ORDER BY created_at, id`).
  - `check_memo_change(q, memo)` (checks existence, immutable `created_at`/`created_by`, and valid `modified_by`).
  - `update_memo(tx, memo, *, expected_modified_at)`: re-checks `expected_modified_at` inside the write transaction; raises `ValidationError(ErrorCode.REFERENCE_NOT_FOUND, entity_ids=(memo.id,), detail={"entity": "memo", "reason": "changed"})` on missing or mismatched state; updates only `title`, `body`, `modified_at`, `modified_by`.
  - `delete_memo(tx, memo_id, *, expected_modified_at, expected_links) -> int`: re-checks `expected_modified_at` and current link count inside the write transaction (also rejecting non-`int` `expected_links`), deletes the memo, and verifies exact `ON DELETE CASCADE` link deletion while confirming other memos' links are untouched.
- **Memo-link CRUD & Batch Queries:**
  - `insert_memo_link(tx, link)`: verifies memo (`entity="memo"`), target (`entity=link.target_kind`), and author exist; maps duplicate `(memo_id, <target_id>)` to `ValidationError(ErrorCode.DUPLICATE_ENTITY, entity_ids=(link.memo_id, link.target_id), detail={"entity": "memo_link"})`.
  - `delete_memo_link(tx, memo_id, target_kind, target_id)`: verifies memo (`entity="memo"`) and specific link (`entity="memo_link"`) exist and deletes only that single row.
  - `memo_link_exists(q, memo_id, target_kind, target_id) -> bool`.
  - `list_links_for_memo(q, memo_id)` (verified via `EXPLAIN QUERY PLAN` to use `memo_link_by_memo`) and `list_links_for_memos(q, memo_ids, *, chunk=None)` (chunked `IN` list using `QUERY_CHUNK = 400`).
  - Reverse lookups `list_memos_for_document`, `list_memos_for_quotation`, `list_memos_for_code`, and `list_memos_for_target` (verified via `EXPLAIN QUERY PLAN` to use `memo_link_by_document`, `memo_link_by_quotation`, and `memo_link_by_code`).
  - `MemoLinkCounts` and `count_memo_links_by_memo(q)` computing per-kind link counts in a single `GROUP BY memo_id` SQL query (zero N+1).
- **Metadata-only revision helpers:**
  - `get_current_revision_meta(q, document_id) -> tuple[RevisionId, int] | None`, `list_revision_seqs(q, revision_ids, *, chunk=None)`, and `list_current_revision_seqs(q, document_ids, *, chunk=None)` so `get_memo` and document evidence resolution never read revision text or original bytes.
- **Quotation comment update:**
  - `update_quotation_comment(tx, quotation_id, *, comment, modified_at, modified_by, expected_modified_at)` validating all inputs, re-checking `expected_modified_at` (`REFERENCE_NOT_FOUND`, `entity="quotation"`, `reason="changed"` on missing/mismatch), and running `UPDATE quotation SET comment = ?, modified_at = ?, modified_by = ? WHERE id = ? AND modified_at = ?` without touching any other column or any `coding` row.
- Updated `tests/storage/test_repo.py::test_revisions_cannot_be_changed_through_the_repository` to explicitly allowlist the four new A8.2 repository mutators (`update_quotation_comment`, `update_memo`, `delete_memo`, `delete_memo_link`) and assert their exact `UPDATE` column lists and `DELETE FROM` targets.

### 2.3 Shared Single-Transaction Quotation Context (`src/aspicioqda/app/context.py`)
- Extracted `quotation_context_in_read(read: Reader, quotation_id: QuotationId, anchor: CpRange) -> QuotationContext` so `quotation_context(session, ...)` and `app.memos.resolve_memo_evidence` share one single fail-closed implementation inside a single `store.read()` transaction with zero nested reads and identical 9-step validation order and error codes.

### 2.4 Application Memos & Evidence Navigation (`src/aspicioqda/app/memos.py` — 100% Qt-free)
- Frozen, slotted DTOs: `MemoTarget` (with `.document()`, `.quotation()`, `.code()` constructors validating canonical UUIDs), `MemoSummary`, `DocumentMemoLink`, `QuotationMemoLink` (typed `CpRange` anchor, metadata-only `revision_seq` and `is_current_revision`), `CodeMemoLink`, `MemoLinkView`, `MemoDetail`, `DocumentEvidence`, `CodeEvidence`, `QuotationEvidence`, `ResolvedEvidence`, `MemoChange`, `MemoDeletion`, `MemoLinkResult`, `MemoUnlinkResult`.
- **Single-read queries:** `list_memos`, `get_memo`, `memos_for_target`, `resolve_memo_evidence`.
  - `resolve_memo_evidence` verifies memo existence and link membership in `memo_link`, resolves documents by ID (metadata only), validates the full code hierarchy fail-closed via `app.hierarchy.validated_children` (returning root-to-code `path` or raising `IntegrityError(INVALID_STORED_RECORD, detail={"entity": "code", "reason": "code_hierarchy"})`), and resolves quotations in the same read transaction via `quotation_context_in_read` with `can_jump_to_document == context.is_current_revision` (historical revisions return full verified historical context with `can_jump_to_document=False` and zero re-anchoring).
- **Transactional commands:** `create_memo` (additive, atomic memo + optional `initial_link` rollback on missing target, no backup), `edit_memo` (pre-backup stale-view check, no-op skips backup & write, mandatory pre-destructive backup on actual edit, links untouched), `delete_memo` (pre-backup stale-view check on fields + link set + link count, mandatory pre-destructive backup, verified cascade deleting only links), `link_memo` (additive, no backup, does not touch `memo.modified_at`), `unlink_memo` (pre-backup existence check, mandatory pre-destructive backup, deletes only the single link, preserves memo + target and `memo.modified_at`).

### 2.5 Quotation Comment Editing & `QuotationView.modified_at` Decision (`app/queries.py`, `app/commands.py`, `tools/a91a_golden.py`)
- Added `modified_at: str = ""` to `QuotationView` in `src/aspicioqda/app/queries.py` (populated from `quotation.modified_at` in `_view`, mirroring `CodeNode.modified_at` from Stage 5.8).
- Added `QuotationCommentChange` and `edit_quotation_comment(session, quotation_id, *, expected, comment)` in `src/aspicioqda/app/commands.py`:
  - Validates `comment` via `check_quotation_comment`, checks `expected` (`quotation_id`, `document_id`, anchor fields, `text_snapshot`, `comment`, and `modified_at` when non-empty) before backup or write;
  - No-op returns `QuotationCommentChange(quotation_id, changed=False, backup=None)` without backup or write;
  - Empty -> non-empty is purely additive (no backup); non-empty -> different non-empty or empty (`""`) takes mandatory `session.ensure_pre_destructive_backup()` (`detail={"reason": "pre_change_backup"}` on failure);
  - Writes only `comment`, `modified_at`, `modified_by` in one `BEGIN IMMEDIATE` transaction.
- **Explicit design choice on A9.1a golden (`tools/a91a_golden.py`):**
  - `tests/app/test_app_a91a_goldens.py` calls `tools/a91a_golden.py::World.walk()`, which generically serializes all dataclass fields of `QuotationView` and hashes the result against `PINNED_BODY_SHA256` in `tests/app/golden/a9_1a_baseline.json` (which states `"Timestamps are not part of any captured DTO"`).
  - Adding `modified_at` to `QuotationView` introduced a live UTC timestamp field into that generic walk. Rather than regenerating or mutating `tests/app/golden/a9_1a_baseline.json` or its pinned hashes, `World.walk()` in `tools/a91a_golden.py` now validates `QuotationView.modified_at` via `parse_timestamp(...)` and omits `modified_at` from the A9.1a baseline projection. `tests/app/golden/a9_1a_baseline.json`, `PINNED_BODY_SHA256`, and `PINNED_INPUTS_SHA256` remain byte-for-byte untouched, while A9.4 `ShownRetrieval` benefits from full field-for-field staleness detection (including both `comment` and `modified_at`).

## 3. Verification Commands and Raw Results

### 3.1 Focused A8.2 Verification
```powershell
$env:TMPDIR = "C:\Users\marco\AppData\Local\Temp"
$env:TEMP = "C:\Users\marco\AppData\Local\Temp"
$env:TMP = "C:\Users\marco\AppData\Local\Temp"
.venv\Scripts\python.exe -I -m pytest tests/unit/test_memos.py tests/storage/test_repo_memos.py tests/app/test_memos.py tests/app/test_quotation_comment.py tests/meta/ -q --tb=short
```
Result: **155 passed in 10.12s** (exit code 0).

Repository mutator guard verification:
```powershell
.venv\Scripts\python.exe -I -m pytest tests/storage/test_repo.py -q --tb=short
```
Result: **35 passed in 3.06s** (exit code 0).

### 3.2 Full Quality Gate (`tools/check.py`)
Command executed from `C:\Users\marco\orca\workspaces\AspicioQDA\m4-a8-2`:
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
| `ruff format` | **PASS** | `291 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 212 source files` |
| `import-linter` | **PASS** | `Analyzed 103 files, 569 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3359 passed, 5 skipped, 85 deselected in 638.53s (0:10:38)` |
| `pytest large` (`-m large`) | **PASS** | `85 passed, 3364 deselected in 511.65s (0:08:31)` |

The 5 skipped tests in `pytest` are the same pre-existing environmental/platform skips as the A8.1 and A9 closure baselines (`test_location.py:285`, `test_locking.py:392` symlink privilege; `test_ui_a93c32_modal_focus.py:329,348` and `test_ui_a93c3_geometry.py:289` native Windows platform guards).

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

Modified tracked files (8):
- `src/aspicioqda/app/commands.py`
- `src/aspicioqda/app/context.py`
- `src/aspicioqda/app/queries.py`
- `src/aspicioqda/domain/memos.py`
- `src/aspicioqda/storage/repo.py`
- `tests/storage/test_repo.py`
- `tests/unit/test_memos.py`
- `tools/a91a_golden.py`

New untracked files (5):
- `docs/evidence/a8-2/A82_EVIDENCE.md`
- `src/aspicioqda/app/memos.py`
- `tests/app/test_memos.py`
- `tests/app/test_quotation_comment.py`
- `tests/storage/test_repo_memos.py`

## 5. Known Limitations and Out-of-Scope Items

- **Explicitly out of scope for A8.2 (deferred to A8.3 / M6):**
  - Zero changes in `src/aspicioqda/ui/` (Memos UI, `Ctrl+M`, central tab 2, worker requests, and quotation comment dialogs belong to A8.3).
  - No memo Markdown export (`A12`/`M6`), no `delete_document`/`delete_quotation`/`delete_code` commands, and no schema or documentation sync changes (`DATA_MODEL.md`, `PROJECT_HANDOFF.md`, `MVP_SCOPE.md`, `ROADMAP.md` untouched).
- **Native Windows UI run:** Headless `offscreen` Qt tests ran as part of `tools/check.py`; no separate native `ASPICIOQDA_UI_TEST_PLATFORM=windows` run was executed because `src/aspicioqda/ui/` was not modified.
- **TMPDIR note:** Running under Orca sets a 74-character `TMPDIR`; `TMPDIR`, `TEMP`, and `TMP` were set to `C:\Users\marco\AppData\Local\Temp` for the full quality gate so pre-existing long-path tests remain within Windows `MAX_PATH`.
