# AspicioQDA Increment A8.3 Evidence Record

Status: **ACCEPTED WITH EXPLICIT LIMITATIONS — independently audited clean and formally accepted by owner on 2026-12-02 after manual native Windows desktop QA.**

## 1. Baseline and Workspace Verification

| Item | Verified Value |
|---|---|
| Child worktree path | `C:\Users\marco\orca\workspaces\AspicioQDA\m4-a8-3` |
| Branch | `OcraOcra/m4-a8-3` (branched from `OcraOcra/m4-a8-2`) |
| Base commit (`git rev-parse --short HEAD`) | `5888bcc` (`feat(app): add memo repository, transactional commands, evidence navigation, and quotation comments (A8.2)`) |
| Parent commit | `bcdab07` (`feat(storage): add schema v3 memos, 2->3 migration, and domain validation (A8.1)`) |
| Grandparent commit | `dac9b53` (`docs(handoff): record A9 closeout and next milestone`) |
| Working tree at start (`git status --porcelain=v1`) | Clean (empty) |
| Base HEAD before authorized commit | `5888bcc` (single local commit authorized on `OcraOcra/m4-a8-3` after independent audit and manual desktop QA; no `git push` or remote PR) |
| Python / Qt / SQLite runtime | Python 3.15.2 (`.venv`, isolated mode `-I`, offline install from `C:\Users\marco\Projects\AspicioQDA\.wheelhouse`), PySide6-Essentials 6.12.0, SQLite 3.53.4 |
| `C:\Users\marco\Projects\AspicioQDA`, `m4-a8-1`, `m4-a8-2` | Untouched |
| `domain/`, `storage/`, `app/`, `interchange/`, `DATA_MODEL.md`, ADRs, `MVP_SCOPE.md`, `ROADMAP.md`, `PROJECT_HANDOFF.md` | Untouched |

## 2. Summary of Changes and Design Choices

### 2.1 Asynchronous `SessionWorker` & Content-Free Spanish Messages (`src/aspicioqda/ui/worker.py`, `src/aspicioqda/ui/messages.py`)
- Wired all `app.memos` queries/commands and `app.commands.edit_quotation_comment` off the Qt GUI thread through immutable frozen slotted request types:
  - **Reads (non-exclusive):** `LoadMemos`, `LoadMemo`, `LoadMemosForTarget`, `LoadMemoLinkOptions` (returning `MemoLinkOptions`), and `ResolveMemoEvidence`.
  - **Writes (added to `MainWindow.CHANGES`, one-change-at-a-time exclusive):** `CreateMemo`, `EditMemo`, `DeleteMemo`, `LinkMemo`, `UnlinkMemo`, and `EditQuotationComment`.
- Extended `ErrorInfo` with optional content-free fixed tokens `entity: str | None = None` and `field: str | None = None`, populated strictly for A8.3 memo and quotation-comment requests (`_DETAIL_TOKEN_REQUESTS`) so all pre-existing request types preserve byte-for-byte identical `ErrorInfo` equality.
- Added complete Spanish UI strings and error formatters (`messages.memo_error_text`, `messages.quotation_comment_error_text`, `messages.memo_delete_confirmation`, `messages.memo_unlink_confirmation`, `messages.BUSY` entries) using `\uXXXX` escapes only, with zero research content, entity names, memo titles/bodies, quotation comments, or paths in logs or error messages.

### 2.2 Binding Central Tab Placement & `Ctrl+M` (`src/aspicioqda/ui/main_window.py`)
- Added **Memos** (`self.memos_panel`) as a **non-closable central tab at index `2`** in `self.center_tabs`, preserving `Documento` at index `0` and `Citas codificadas` at index `1`.
- Added the **`Ctrl+M`** window shortcut (`self.action_show_memos`) and a discoverable **`Memos`** menu (`self.memos_menu` / `self.memos_menu_button`) on the second toolbar row (`memos_bar`, alongside `Grupos` without adding a toolbar break), switching to and focusing tab `2` with zero shortcut collisions and graceful empty-state handling when no project is open.
- Lazy-loaded `LoadMemos` on first visit to the `Memos` tab or contextual target-memo dialog so opening projects without using Memos incurs zero extra startup queries and preserves existing read-only request logs.
- Preserved existing exact context-menu action lists on `documents` and `coded_quotations`, existing `QSplitter` count (`2`), and exact native Windows minimum window geometry (`479 x 545` measured on fresh `MainWindow` via `ASPICIOQDA_UI_TEST_PLATFORM=windows`, with zero width/height/splitter delta when switching to `Memos`).

### 2.3 Central Memos Workspace (`src/aspicioqda/ui/memos_panel.py`) & Modal Dialogs (`src/aspicioqda/ui/memo_dialogs.py`)
- **Master list:** Sorted by Spanish collation (`QCollator(QLocale("es"))`, then exact code points, then `memo_id`), displaying each memo's verbatim title, project-memo vs linked badge (`Memo de proyecto` / `Vinculado`), concise per-kind link counts (`doc.`, `cit.`, `cod.`), and calm empty states.
- **Verbatim editor:** Single-line `QLineEdit` title + `QPlainTextEdit` body preserving text verbatim (zero trimming, zero Unicode normalization), created/modified metadata, live validation hints, and dirty/unsaved state.
- **Unsaved-changes guard:** Prompts `Guardar` / `Descartar` / `Cancelar` before switching memos, reloading, linking/unlinking while dirty, closing the project, or closing the main window (`closeEvent`); cancelling preserves typed edits untouched.
- **CRUD & Link flows:** `Nuevo memo`, `Guardar` (handling stale-view `REFERENCE_NOT_FOUND` / `reason="changed"` calmly without overwriting the editor so the analyst can inspect/reload), `Descartar / Recargar`, `Eliminar memo` (confirmation showing link count and explicitly stating linked documents, quotations, and codes stay untouched), `Vincular...` (`MemoLinkDialog` showing calm Spanish `DUPLICATE_ENTITY` message on duplicates), and `Desvincular` (confirmation stating both memo and target stay intact).

### 2.4 Evidence Navigation by ID (`resolve_memo_evidence`) & Bidirectional Contextual Access
- Added `CodeTree.reveal_code(code_id)` in `src/aspicioqda/ui/code_tree.py` to expand the full root-to-code ancestor path, select the node, and scroll it into view.
- `open_selected_memo_evidence` submits `ResolveMemoEvidence(memo_id, target)` through `SessionWorker` strictly by ID (never text search):
  - `DocumentEvidence`: opens the document and switches `center_tabs` to `Documento` (index `0`).
  - `CodeEvidence`: expands ancestors via `CodeTree.reveal_code` and focuses `CodeTree`.
  - `QuotationEvidence` (`can_jump_to_document=True`, current revision): jumps to the quotation in `Documento` via ID-based `_navigate`.
  - `QuotationEvidence` (`can_jump_to_document=False`, historical revision): opens modal `ContextDialog(..., can_navigate=False)` showing verified historical context clearly labeled as `Revision anterior (n.o N)` with `go_button` hidden, zero re-anchoring, and zero misleading jump to the newer document revision, restoring focus on close.
- **Bidirectional contextual access (`TargetMemosDialog`, `MemoCreateDialog`):** Exposed for documents (`action_document_memos`), codes (`action_code_memos` + `codes` context menu), and quotations (`action_quotation_memos` + `document_quotations` context menu, working on both `Documento` and `Citas codificadas` tabs) to inspect linked memos (`memos_for_target`), open one in tab `2`, link an existing memo (`link_memo`), or create a new memo atomically linked to that target (`create_memo(..., initial_link=target)`).

### 2.5 Differentiated Quotation Comment Dialog (`UX_WORKFLOWS.md` §4)
- Strictly separates **`Comentario de la cita`** (`quotation.comment`) from **`Memo`** (`memo`/`memo_link`).
- Exposed via **`Comentario de la cita...`** (`action_quotation_comment`) on `memos_bar` and in `document_quotations`'s context menu, operating on the active quotation in either `Documento` or `Citas codificadas`.
- `QuotationCommentDialog` displays a read-only quotation snippet (`text_snapshot` + code-point range) and a verbatim plain-text editor initialized with `quotation.comment` (zero trimming/normalization, supports clearing back to `""`).
- Runs `EditQuotationComment` via `SessionWorker`, refreshes both document quotations and coded quotations (`comment` and `modified_at`) immediately after saving so consecutive edits never raise false stale conflicts, handles stale conflicts cleanly (`REFERENCE_NOT_FOUND`), keeps anchors/`text_snapshot`/codings untouched, and restores focus cleanly on modal close per `A9.3c.3.2`.

## 3. Verification Commands and Raw Results (Complete Chronological Record)

All commands executed through `.venv\Scripts\python.exe -I` (Python 3.15.2) with `TMPDIR`, `TEMP`, and `TMP` set to `C:\Users\marco\AppData\Local\Temp`.

### 3.1 Chronological Remediation Notes
1. **Full gate Run 1 (pre-remediation):** Exited 1 with 8 failures in `pytest`: 7 existing worker tests (`test_ui_a92a_worker.py`, `test_ui_a93c1_context_worker.py`) asserted exact `ErrorInfo` equality without `entity`/`field` on non-memo requests, and `test_ui_a93c3_journey.py` asserted a strict allowlist of read-only requests on open (before visiting Memos). Fixed in `worker.py` (scope `entity`/`field` extraction to `_DETAIL_TOKEN_REQUESTS`) and `main_window.py` (lazy-load `LoadMemos` on first Memos visit or contextual access). Zero existing assertions weakened.
2. **Full gate Run 2:** Exited 0 (**8/8 PASS**: `3370 passed, 5 skipped`, `85 passed` in `large`).
3. **Native Windows `tests/ui` Run 1:** Exited 1 (`981 passed, 1 failed, 12 skipped`): `tests/ui/test_ui_a7_geometry.py::test_no_read_request_has_a_longer_busy_message_than_the_longest_one_that_existed_before_a7` caught that `messages.BUSY["LoadMemoLinkOptions"]` (`"Cargando elementos vinculables..."`, 195 px natively) exceeded the 181 px pre-A7 read-message width budget. Shortened the three verbose memo read busy texts in `messages.py` (`"Buscando memos..."`, `"Cargando vinculos..."`, `"Abriendo evidencia..."`), verified `test_ui_a7_geometry.py` natively (`8 passed in 27.03s`), and re-ran both full suites on the final tree.

### 3.2 Final Native Windows UI Verification Pass (`ASPICIOQDA_UI_TEST_PLATFORM=windows`)
Command executed from `C:\Users\marco\orca\workspaces\AspicioQDA\m4-a8-3` in a fresh process:
```powershell
$env:TMPDIR = "C:\Users\marco\AppData\Local\Temp"
$env:TEMP = "C:\Users\marco\AppData\Local\Temp"
$env:TMP = "C:\Users\marco\AppData\Local\Temp"
$env:ASPICIOQDA_UI_TEST_PLATFORM = "windows"
.venv\Scripts\python.exe -I -m pytest tests/ui -q --tb=short
```
Result: **Exit code 0 — `982 passed, 12 skipped in 623.49s (0:10:23)`**.
- All native-only Windows geometry (`479 x 545`, constrained usable screen) and `A9.3c.3.2` modal focus restoration guards executed and passed.
- The 12 skips are the pre-existing intentional `ASPICIOQDA_A93E_NATIVE_CLIPBOARD=1` guards in `tests/ui/test_ui_a93e_exact_copy.py` (`lines 389, 419, 435, 447, 539`).

### 3.3 Final Full Quality Gate (`tools/check.py`)
Command executed on the final tree from `C:\Users\marco\orca\workspaces\AspicioQDA\m4-a8-3`:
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
| `ruff format` | **PASS** | `295 files already formatted` |
| `ruff check` | **PASS** | `All checks passed!` |
| `mypy` | **PASS** | `Success: no issues found in 215 source files` |
| `import-linter` | **PASS** | `Analyzed 106 files, 595 dependencies. Contracts: 8 kept, 0 broken.` |
| `pytest` (`-m "not large"`) | **PASS** | `3370 passed, 5 skipped, 85 deselected in 557.51s (0:09:17)` |
| `pytest large` (`-m large`) | **PASS** | `85 passed, 3375 deselected in 463.95s (0:07:43)` |

The 5 skipped tests in `pytest` are the same pre-existing environmental/platform skips as the A8.2 baseline (`test_location.py:285`, `test_locking.py:392` symlink privilege; `test_ui_a93c32_modal_focus.py:329,348` and `test_ui_a93c3_geometry.py:289` native Windows platform guards, all 3 of which ran and passed in §3.2).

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

Modified tracked files (6):
- `src/aspicioqda/ui/code_tree.py`
- `src/aspicioqda/ui/main_window.py`
- `src/aspicioqda/ui/messages.py`
- `src/aspicioqda/ui/worker.py`
- `tests/ui/conftest.py`
- `tests/ui/test_ui_a96_retrieval_tab.py` (adjusted only the 3 hardcoded `center_tabs.count() == 2` assertions to `3` and asserted index `2 == memos_panel` / `"Memos"`)

New untracked files (4):
- `docs/evidence/a8-3/A83_EVIDENCE.md`
- `src/aspicioqda/ui/memo_dialogs.py`
- `src/aspicioqda/ui/memos_panel.py`
- `tests/ui/test_ui_a83_memos.py`

## 5. Known Limitations and Out-of-Scope Items

- **Out of scope for A8.3:**
  - Memo Markdown export (`A12`/`M6`).
  - `delete_document`, `delete_quotation`, and `delete_code` UI commands.
  - Documentation synchronization (`DATA_MODEL.md`, `ROADMAP.md`, `PROJECT_HANDOFF.md`, `MVP_SCOPE.md`, `UX_WORKFLOWS.md`, ADRs) deferred to a separate authorized commit.
- **Accessibility / manual desktop QA:** Functional manual desktop QA on native Windows passed all 6 checks (see §6), and automated offscreen/native Windows tests cover keyboard navigation (`Ctrl+M`, tab chain, modal Escape/Cerrar, Enter on linked evidence) and native Windows geometry (`479 x 545`). Live screen-reader checks (Narrator/NVDA), high-contrast themes, and 200% DPI scaling remain carried forward to cross-cutting `A13`/`A14` verification.
- **Pre-existing `+1 px` `group_hint` height shift:** Fresh `MainWindow.minimumSizeHint()` on native Windows is exactly `479 x 545`; populating `group_hint` on an empty-groups project produces the pre-existing `+1 px` shift (`479 x 546`) already tracked in `PROJECT_HANDOFF.md` §6, untouched by A8.3.

## 6. Independent Audit and Formal Owner Acceptance (2026-12-02)

- **Independent read-only audit (`Aspicio-Auditor`, 2026-12-02):** **APROBADO LIMPIO** (zero blockers, zero open findings). Independently verified `_scan_sources()`, `ruff format --check src tests tools` (229 files), `ruff check src tests tools`, `mypy src tests tools` (215 files), `lint-imports` (8/8 contracts kept across 106 files and 595 dependencies), and `63 passed in 60.46s` focused native Windows UI tests (`ASPICIOQDA_UI_TEST_PLATFORM=windows`).
- **Owner manual native Windows desktop QA (2026-12-02, `.venv\Scripts\python.exe -I -m aspicioqda.ui`):** **6/6 checks PASS**:
  1. `Ctrl+M` shortcut and non-closable central **Memos** tab (index `2`) preserving layout and minimum window geometry.
  2. Verbatim Unicode editing, unsaved-changes guard (`Guardar` / `Descartar` / `Cancelar`), and close/reopen persistence.
  3. Bidirectional evidence navigation by ID across documents, nested codes, and quotations.
  4. Linked memos dialog (`Memos vinculados...`) accessible from documents, codes, and quotations.
  5. Unlink and delete confirmation safety preserving linked documents, quotations, and codes intact.
  6. Differentiated **"Comentario de la cita..."** modal dialog including consecutive edits without false stale-view conflicts and intact quotation anchors/codings.
- **Formal acceptance decision:** Owner formally accepted increment `A8.3` with the explicit limitations recorded in §5 and authorized one isolated local commit on branch `OcraOcra/m4-a8-3` (`feat(ui): add memos surface, Ctrl+M shortcut, evidence links and quote comments (A8.3)`), with no `git push` or remote pull request.
